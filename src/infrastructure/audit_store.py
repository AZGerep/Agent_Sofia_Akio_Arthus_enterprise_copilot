"""Tamper-evident append-only audit store for Sofia core.

This is not a replacement for immutable cloud storage. It is the strongest
connector-free local implementation: redaction before append, HMAC signature,
hash chain, fsync and verification helpers. It provides the contract to swap to
Blob immutable storage/Event Hub later without changing domain code.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.domain.privacy_redaction import hmac_ref, redact_for_persistence
from src.utils.config import get_settings

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class AuditReceipt:
    event_id: str
    event_hash: str
    previous_hash: str
    signature: str
    path: str


@dataclass(frozen=True)
class AuditVerificationResult:
    valid: bool
    event_count: int
    errors: list[str]
    last_hash: str


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


class HashChainAuditStore:
    def __init__(self, path: str | Path | None = None) -> None:
        settings = get_settings()
        self.path = Path(path or (Path(settings.data_dir) / "enterprise" / "audit_chain.jsonl")).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._secret = settings.user_hash_salt.encode("utf-8")

    def _last_hash_locked(self) -> str:
        if not self.path.exists():
            return GENESIS_HASH
        last = GENESIS_HASH
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    try:
                        item = json.loads(line)
                        last = str(item.get("event_hash") or last)
                    except json.JSONDecodeError:
                        return "CORRUPTED"
        return last

    def append_event(
        self,
        *,
        event_type: str,
        decision_id: str | None,
        actor_subject: str,
        tenant_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AuditReceipt:
        redacted_payload, _, _ = redact_for_persistence(payload or {})
        assert isinstance(redacted_payload, dict)
        with self._lock:
            previous_hash = self._last_hash_locked()
            event = {
                "event_id": str(uuid.uuid4()),
                "event_type": event_type,
                "decision_id": decision_id,
                "actor_subject_hash": hmac_ref(actor_subject, prefix="actor"),
                "tenant_id": tenant_id or "default",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "payload_redacted": redacted_payload,
                "previous_hash": previous_hash,
            }
            event_hash = hashlib.sha256(_canonical(event).encode("utf-8")).hexdigest()
            signature = hmac.new(self._secret, event_hash.encode("utf-8"), hashlib.sha256).hexdigest()
            event["event_hash"] = event_hash
            event["signature"] = signature
            with self.path.open("a+", encoding="utf-8") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                handle.write(_canonical(event) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return AuditReceipt(event_id=event["event_id"], event_hash=event_hash, previous_hash=previous_hash, signature=signature, path=str(self.path))

    def verify_chain(self) -> AuditVerificationResult:
        errors: list[str] = []
        previous = GENESIS_HASH
        count = 0
        if not self.path.exists():
            return AuditVerificationResult(True, 0, [], GENESIS_HASH)
        with self.path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                count += 1
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    errors.append(f"line_{line_no}:invalid_json")
                    continue
                if item.get("previous_hash") != previous:
                    errors.append(f"line_{line_no}:previous_hash_mismatch")
                stored_hash = str(item.get("event_hash") or "")
                stored_signature = str(item.get("signature") or "")
                item_for_hash = {k: v for k, v in item.items() if k not in {"event_hash", "signature"}}
                computed_hash = hashlib.sha256(_canonical(item_for_hash).encode("utf-8")).hexdigest()
                computed_sig = hmac.new(self._secret, computed_hash.encode("utf-8"), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(stored_hash, computed_hash):
                    errors.append(f"line_{line_no}:event_hash_mismatch")
                if not hmac.compare_digest(stored_signature, computed_sig):
                    errors.append(f"line_{line_no}:signature_mismatch")
                previous = stored_hash or computed_hash
        return AuditVerificationResult(valid=not errors, event_count=count, errors=errors, last_hash=previous)


_default_audit_store: HashChainAuditStore | None = None
_default_lock = threading.Lock()


def get_audit_store() -> HashChainAuditStore:
    global _default_audit_store
    if _default_audit_store is None:
        with _default_lock:
            if _default_audit_store is None:
                _default_audit_store = HashChainAuditStore()
    return _default_audit_store


def reset_audit_store_for_tests(path: str | Path) -> HashChainAuditStore:
    global _default_audit_store
    with _default_lock:
        _default_audit_store = HashChainAuditStore(path)
        if _default_audit_store.path.exists():
            _default_audit_store.path.unlink()
        return _default_audit_store
