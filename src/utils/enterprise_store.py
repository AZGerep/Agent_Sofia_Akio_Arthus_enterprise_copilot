"""Server-side decision, review and audit persistence for Sofia.

This implementation is intentionally connector-free but no longer naive:
- decisions are redacted/minimized before persistence;
- every stored decision gets a business access scope;
- audit events are appended to a tamper-evident HMAC hash chain;
- human review lifecycle is stored server-side and cannot be replayed/double-approved.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.domain.access_policy import build_scope_for_decision
from src.domain.human_review_lifecycle import (
    ReviewAction,
    ReviewLifecycleState,
    ReviewStatus,
    action_from_human_decision,
    transition_review_state,
)
from src.domain.privacy_redaction import assert_no_raw_pii, hmac_ref, redact_decision_for_persistence, redact_for_persistence
from src.infrastructure.audit_store import HashChainAuditStore
from src.utils.config import get_settings


class DecisionNotFoundError(KeyError):
    """Raised when a decision cannot be found in the server-side store."""


@dataclass(frozen=True)
class StoredDecisionRef:
    decision_id: str
    review_ticket_id: str | None
    audit_event_id: str | None


class EnterpriseDecisionStore:
    def __init__(self, base_dir: str | Path | None = None) -> None:
        settings = get_settings()
        self.base_dir = Path(base_dir or settings.data_dir).expanduser().resolve() / "enterprise"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._decisions: dict[str, dict[str, Any]] = {}
        self._reviews: dict[str, list[dict[str, Any]]] = {}
        self._review_states: dict[str, ReviewLifecycleState] = {}
        self._decision_path = self.base_dir / "decisions.jsonl"
        self._review_path = self.base_dir / "reviews.jsonl"
        self._review_state_path = self.base_dir / "review_states.jsonl"
        self.audit_store = HashChainAuditStore(self.base_dir / "audit_chain.jsonl")
        self._load()

    def _load_jsonl(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def _load(self) -> None:
        for item in self._load_jsonl(self._decision_path):
            decision_id = str(item.get("decision_id") or "")
            if decision_id:
                self._decisions[decision_id] = item
        for item in self._load_jsonl(self._review_path):
            decision_id = str(item.get("decision_id") or "")
            if decision_id:
                self._reviews.setdefault(decision_id, []).append(item)
        for item in self._load_jsonl(self._review_state_path):
            try:
                state = ReviewLifecycleState.from_dict(item)
                self._review_states[state.ticket_id] = state
            except Exception:
                continue

    @staticmethod
    def _append_jsonl(path: Path, payload: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

    def _persist_review_state(self, state: ReviewLifecycleState) -> None:
        self._review_states[state.ticket_id] = state
        self._append_jsonl(self._review_state_path, state.to_dict())

    def save_decision(self, decision: dict[str, Any], *, created_by: str, tenant_id: str | None = None) -> StoredDecisionRef:
        decision_id = str(decision.get("decision_id") or "")
        if not decision_id:
            raise ValueError("decision_id_required")
        access_scope = build_scope_for_decision(decision, owner_subject=created_by, tenant_id=tenant_id).to_dict()
        sanitized = redact_decision_for_persistence(decision)
        sanitized["access_scope"] = access_scope
        sanitized["server_store"] = {
            "created_by_hash": hmac_ref(created_by, prefix="subject"),
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "immutability_model": "server_side_decision_reference_required_for_human_review",
            "privacy_profile": "redacted_before_persistence",
            "audit_model": "hmac_hash_chain",
        }
        assert_no_raw_pii(sanitized)

        with self._lock:
            self._decisions[decision_id] = sanitized
            self._append_jsonl(self._decision_path, sanitized)
            receipt = self.audit_store.append_event(
                event_type="decision_created",
                decision_id=decision_id,
                actor_subject=created_by,
                tenant_id=access_scope.get("tenant_id"),
                payload={
                    "decision_id": decision_id,
                    "audience": sanitized.get("audience"),
                    "risk": sanitized.get("audit", {}).get("risk_score") if isinstance(sanitized.get("audit"), dict) else None,
                    "workflow_quality": sanitized.get("workflow_quality"),
                    "access_scope": access_scope,
                },
            )
            sanitized["server_store"]["audit_event_id"] = receipt.event_id
            human_review = sanitized.get("human_review") if isinstance(sanitized.get("human_review"), dict) else {}
            ticket_id = human_review.get("ticket_id") if human_review else None
            if ticket_id and human_review.get("required"):
                state = ReviewLifecycleState(
                    ticket_id=str(ticket_id),
                    decision_id=decision_id,
                    status=ReviewStatus.CREATED,
                    required=True,
                )
                self._persist_review_state(state)
        return StoredDecisionRef(decision_id=decision_id, review_ticket_id=ticket_id, audit_event_id=receipt.event_id)

    def get_decision(self, decision_id: str) -> dict[str, Any]:
        with self._lock:
            decision = self._decisions.get(decision_id)
            if not decision:
                raise DecisionNotFoundError(decision_id)
            return json.loads(json.dumps(decision))

    def _get_or_create_review_state(self, decision: dict[str, Any], ticket_id: str) -> ReviewLifecycleState:
        state = self._review_states.get(ticket_id)
        if state:
            return state
        return ReviewLifecycleState(ticket_id=ticket_id, decision_id=str(decision.get("decision_id")), status=ReviewStatus.CREATED, required=True)

    def add_review_event(self, decision_id: str, review_event: dict[str, Any], *, actor_subject: str) -> dict[str, Any]:
        decision = self.get_decision(decision_id)
        ticket_id = str(review_event.get("ticket_id") or "")
        if not ticket_id:
            raise ValueError("review_ticket_id_required")
        redacted_event, _, _ = redact_for_persistence(review_event)
        assert isinstance(redacted_event, dict)
        assert_no_raw_pii(redacted_event)
        actor_hash = hmac_ref(actor_subject, prefix="reviewer")
        action = action_from_human_decision(str(review_event.get("decision") or ""))
        with self._lock:
            state = self._get_or_create_review_state(decision, ticket_id)
            if state.status == ReviewStatus.CREATED:
                state = transition_review_state(
                    state,
                    action=ReviewAction.START,
                    actor_hash=actor_hash,
                    reason="auto-started by review decision endpoint",
                )
            state = transition_review_state(
                state,
                action=action,
                actor_hash=actor_hash,
                reason=str(review_event.get("reason") or ""),
                quality_gate=review_event.get("quality_gate") if isinstance(review_event.get("quality_gate"), dict) else None,
            )
            self._persist_review_state(state)
            event = {
                **redacted_event,
                "decision_id": decision_id,
                "review_lifecycle": state.to_dict(),
                "stored_at": datetime.now(timezone.utc).isoformat(),
            }
            self._reviews.setdefault(decision_id, []).append(event)
            self._append_jsonl(self._review_path, event)
            self.audit_store.append_event(
                event_type="human_review_decided",
                decision_id=decision_id,
                actor_subject=actor_subject,
                tenant_id=(decision.get("access_scope") or {}).get("tenant_id"),
                payload=event,
            )
        return event

    def list_review_events(self, decision_id: str) -> list[dict[str, Any]]:
        self.get_decision(decision_id)
        with self._lock:
            return json.loads(json.dumps(self._reviews.get(decision_id, [])))

    def verify_audit_chain(self) -> dict[str, Any]:
        result = self.audit_store.verify_chain()
        return {
            "valid": result.valid,
            "event_count": result.event_count,
            "errors": result.errors,
            "last_hash": result.last_hash,
        }

    def reset_for_tests(self) -> None:
        with self._lock:
            self._decisions.clear()
            self._reviews.clear()
            self._review_states.clear()
            for path in (self._decision_path, self._review_path, self._review_state_path, self.audit_store.path):
                if path.exists():
                    path.unlink()


_store: EnterpriseDecisionStore | None = None
_store_lock = threading.Lock()


def get_enterprise_decision_store() -> EnterpriseDecisionStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = EnterpriseDecisionStore()
    return _store


def reset_enterprise_decision_store_for_tests(base_dir: str | Path | None = None) -> EnterpriseDecisionStore:
    global _store
    with _store_lock:
        _store = EnterpriseDecisionStore(base_dir=base_dir)
        _store.reset_for_tests()
        return _store
