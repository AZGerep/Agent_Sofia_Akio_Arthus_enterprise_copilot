"""Akio payload mapper.

All Akio-specific variability must be absorbed here. Downstream Sofia code gets
a stable canonical model and never depends on raw webhook shapes.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

from src.domain.business import normalise_text
from src.integrations.akio.models import AkioCanonicalInteraction, AkioConversationTurn

_ALLOWED_METADATA_KEYS = {
    "dnis",
    "ivr",
    "queue",
    "locale",
    "skill",
    "priority",
    "direction",
    "wrapup_code",
    "callback_requested",
    "provider_event_type",
    "tenant_id",
    "source",
}
_PII_METADATA_KEYS = {"phone", "telephone", "email", "mail", "ssn", "nir", "iban", "rib", "address", "adresse"}
_CHANNEL_ALIASES = {
    "phone": "voice",
    "call": "voice",
    "appel": "voice",
    "voice": "voice",
    "email": "email",
    "mail": "email",
    "chat": "chat",
    "webchat": "chat",
    "sms": "sms",
    "whatsapp": "social",
    "facebook": "social",
    "twitter": "social",
    "x": "social",
    "backoffice": "backoffice",
}


def _opaque(value: Any, *, prefix: str) -> str:
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


def _clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        normalized_key = normalise_text(str(key)).strip()
        if normalized_key in _PII_METADATA_KEYS:
            clean[f"{normalized_key}_hash"] = _opaque(value, prefix=normalized_key)
        elif normalized_key in _ALLOWED_METADATA_KEYS:
            clean[normalized_key] = value
    return clean


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def _conversation_history(raw: Any) -> list[AkioConversationTurn]:
    if not isinstance(raw, list):
        return []
    turns: list[AkioConversationTurn] = []
    for item in raw[-50:]:
        if isinstance(item, str):
            turns.append(AkioConversationTurn(text=item))
            continue
        if not isinstance(item, dict):
            continue
        speaker = normalise_text(str(item.get("speaker") or item.get("role") or "unknown"))
        if speaker not in {"customer", "advisor", "system", "unknown"}:
            speaker = "unknown"
        text = _string_or_none(item.get("text") or item.get("message") or item.get("body")) or ""
        if text:
            turns.append(AkioConversationTurn(speaker=speaker, text=text, timestamp=_string_or_none(item.get("timestamp"))))
    return turns


def map_akio_event_to_canonical(raw_event: dict[str, Any]) -> AkioCanonicalInteraction:
    """Map raw/canonical Akio events into Sofia's canonical Akio model."""
    raw_event = raw_event or {}
    metadata = _clean_metadata(raw_event.get("metadata") if isinstance(raw_event.get("metadata"), dict) else {})
    raw_channel = normalise_text(str(raw_event.get("channel") or metadata.get("channel") or "unknown"))
    channel = _CHANNEL_ALIASES.get(raw_channel, "unknown")

    transcript = _string_or_none(raw_event.get("transcript") or raw_event.get("text"))
    email_body = _string_or_none(raw_event.get("email_body") or raw_event.get("body") or raw_event.get("message"))
    if channel != "email" and not transcript and email_body:
        transcript = email_body
    if channel == "email" and not email_body and transcript:
        email_body = transcript

    raw_customer_ref = (
        raw_event.get("customer_ref")
        or raw_event.get("external_customer_ref")
        or raw_event.get("customer_id")
        or raw_event.get("caller_reference")
    )
    customer_ref = _string_or_none(raw_customer_ref)
    if customer_ref and any(marker in customer_ref for marker in ("@", "+", " ")):
        customer_ref = _opaque(customer_ref, prefix="customer")

    return AkioCanonicalInteraction(
        interaction_id=str(raw_event.get("interaction_id") or raw_event.get("id") or uuid.uuid4()),
        channel=channel,  # type: ignore[arg-type]
        queue=_string_or_none(raw_event.get("queue") or metadata.get("queue")),
        advisor_id=_string_or_none(raw_event.get("advisor_id") or raw_event.get("agent_id")),
        customer_ref=customer_ref,
        transcript=transcript,
        email_body=email_body,
        conversation_history=_conversation_history(raw_event.get("conversation_history") or raw_event.get("history")),
        metadata=metadata,
    )


def to_legacy_akio_payload(interaction: AkioCanonicalInteraction) -> dict[str, Any]:
    """Convert canonical Akio model to the existing domain contract shape."""
    return {
        "interaction_id": interaction.interaction_id,
        "channel": interaction.channel,
        "queue": interaction.queue,
        "agent_id": interaction.advisor_id,
        "external_customer_ref": interaction.customer_ref,
        "transcript": interaction.business_text(),
        "metadata": interaction.metadata,
    }
