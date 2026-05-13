"""Privacy redaction boundary for Sofia persistence and audit.

Runtime objects may briefly contain transcripts and Arthus facts. Persistence and
append-only audit MUST NOT. This module is deterministic and connector-free so it
can be used before the real DLP platform is selected.
"""
from __future__ import annotations

import copy
import hmac
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from src.utils.config import get_settings

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE_RE = re.compile(r"(?:(?:\+|00)33|0)\s*[1-9](?:[\s.\-]?\d{2}){4}\b")
CASE_RE = re.compile(r"\b(?:dossier\s*)?[A-Z]{2,6}[-_]?\d{3,10}\b|\bdossier\s*\d{6,12}\b", re.I)
NIR_RE = re.compile(r"\b[12]\s?\d{2}\s?(0[1-9]|1[0-2])\s?\d{2}\s?\d{3}\s?\d{3}\s?\d{2}\b")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b", re.I)
POSTAL_ADDRESS_HINT_RE = re.compile(r"\b\d{1,4}\s+(rue|avenue|av\.?|boulevard|bd\.?|all[eé]e|chemin|route)\b", re.I)

SENSITIVE_KEYS = {
    "transcript",
    "email",
    "phone",
    "telephone",
    "mobile",
    "caller_reference",
    "external_customer_ref",
    "customer_ref",
    "member_id",
    "member_ref",
    "claim_id",
    "case_id",
    "policy_id",
    "contract_id",
    "value",
    "draft_for_reviewer",
    "final_response",
}
PREVIEW_KEYS = {"response", "message", "snippet", "title", "reason", "comment", "disclaimers"}


@dataclass(frozen=True)
class RedactionResult:
    value: Any
    pii_detected: bool
    detected_types: tuple[str, ...]


def _secret() -> bytes:
    return get_settings().user_hash_salt.encode("utf-8")


def hmac_ref(value: Any, *, prefix: str = "hmac") -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    digest = hmac.new(_secret(), raw.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{prefix}_{digest[:32]}"


def detect_pii(text: str) -> tuple[str, ...]:
    types: list[str] = []
    if EMAIL_RE.search(text):
        types.append("email")
    if PHONE_RE.search(text):
        types.append("phone")
    if NIR_RE.search(text):
        types.append("nir")
    if IBAN_RE.search(text):
        types.append("iban")
    if CASE_RE.search(text):
        types.append("case_or_numeric_identifier")
    if POSTAL_ADDRESS_HINT_RE.search(text):
        types.append("address")
    return tuple(dict.fromkeys(types))


def redact_text(text: str, *, max_preview: int = 500) -> RedactionResult:
    detected = list(detect_pii(text))
    redacted = EMAIL_RE.sub("[EMAIL]", text)
    redacted = PHONE_RE.sub("[PHONE]", redacted)
    redacted = NIR_RE.sub("[NIR]", redacted)
    redacted = IBAN_RE.sub("[IBAN]", redacted)
    redacted = CASE_RE.sub(lambda m: (m.group(0).split()[0] + " [CASE_ID]") if m.group(0).lower().startswith("dossier") else "[CASE_ID]", redacted)
    if len(redacted) > max_preview:
        redacted = redacted[:max_preview] + "…"
    return RedactionResult(value=redacted, pii_detected=bool(detected), detected_types=tuple(dict.fromkeys(detected)))


def _redact_key_value(key: str, value: Any) -> tuple[Any, bool, set[str]]:
    normalized = key.lower()
    pii_types: set[str] = set()
    if value is None or isinstance(value, (bool, int, float)):
        return value, False, pii_types
    if isinstance(value, str):
        detection = redact_text(value)
        pii_types.update(detection.detected_types)
        if normalized in SENSITIVE_KEYS:
            if value:
                out = {
                    f"{normalized}_hash": hmac_ref(value, prefix=normalized[:24] or "field"),
                    f"{normalized}_preview": detection.value if normalized in {"transcript", "response", "message", "reason"} else "[REDACTED]",
                    "pii_detected": detection.pii_detected,
                }
                return out, True, pii_types
            return "[REDACTED]", True, pii_types
        if detection.pii_detected or normalized in PREVIEW_KEYS:
            return detection.value, detection.pii_detected, pii_types
        return value, False, pii_types
    if isinstance(value, list):
        clean: list[Any] = []
        found = False
        for item in value:
            red, item_found, types = redact_for_persistence(item)
            clean.append(red)
            found = found or item_found
            pii_types.update(types)
        return clean, found, pii_types
    if isinstance(value, dict):
        red, found, types = redact_for_persistence(value)
        return red, found, types
    return str(value), False, pii_types


def redact_for_persistence(payload: Any) -> tuple[Any, bool, set[str]]:
    """Recursively sanitize an object before writing it to durable storage."""
    if isinstance(payload, dict):
        result: dict[str, Any] = {}
        found = False
        pii_types: set[str] = set()
        for key, value in payload.items():
            red, is_pii, types = _redact_key_value(str(key), value)
            result[key] = red
            found = found or is_pii
            pii_types.update(types)
        if found:
            result.setdefault("privacy", {})
            if isinstance(result["privacy"], dict):
                result["privacy"]["pii_detected"] = True
                result["privacy"]["detected_types"] = sorted(pii_types)
        return result, found, pii_types
    if isinstance(payload, list):
        clean = []
        found = False
        pii_types: set[str] = set()
        for item in payload:
            red, is_pii, types = redact_for_persistence(item)
            clean.append(red)
            found = found or is_pii
            pii_types.update(types)
        return clean, found, pii_types
    if isinstance(payload, str):
        detection = redact_text(payload)
        return detection.value, detection.pii_detected, set(detection.detected_types)
    return copy.deepcopy(payload), False, set()


def redact_decision_for_persistence(decision: dict[str, Any]) -> dict[str, Any]:
    sanitized, pii_found, types = redact_for_persistence(decision)
    assert isinstance(sanitized, dict)
    sanitized.setdefault("privacy", {})
    if isinstance(sanitized["privacy"], dict):
        sanitized["privacy"].update(
            {
                "persistence_profile": "minimized_redacted_hash_only",
                "pii_detected": pii_found,
                "detected_types": sorted(types),
            }
        )
    return sanitized


def assert_no_raw_pii(payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    detected = detect_pii(text)
    if detected:
        raise ValueError(f"raw_pii_detected:{','.join(detected)}")
