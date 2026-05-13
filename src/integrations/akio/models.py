"""Canonical Akio contracts consumed and emitted by Sofia.

Keep this file boring and stable. Akio payloads may change, but the rest of
Sofia should continue to depend on these canonical models only.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AkioChannel = Literal["voice", "email", "chat", "sms", "social", "backoffice", "unknown"]
AkioCommandName = Literal[
    "display_advisor_card",
    "display_advisor_cards",
    "tag_interaction",
    "raise_priority",
    "attach_summary",
    "attach_response_draft",
    "create_human_review_task",
    "transfer_queue",
    "close_with_reason",
]
AkioCardType = Literal[
    "summary",
    "sentiment_urgency",
    "next_best_action",
    "draft_response",
    "guardrail",
    "arthus_check",
    "empathy",
    "handoff",
]
AkioSeverity = Literal["info", "low", "medium", "high", "critical"]


class AkioConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: Literal["customer", "advisor", "system", "unknown"] = "unknown"
    text: str = Field(default="", max_length=4000)
    timestamp: str | None = None


class AkioCanonicalInteraction(BaseModel):
    """Sofia's stable Akio input model.

    customer_ref must be an opaque system reference or hash, never an email,
    phone number, NIR, street address or IBAN.
    """

    model_config = ConfigDict(extra="forbid")

    interaction_id: str = Field(..., min_length=1, max_length=128)
    channel: AkioChannel = "unknown"
    queue: str | None = Field(default=None, max_length=128)
    advisor_id: str | None = Field(default=None, max_length=128)
    customer_ref: str | None = Field(default=None, max_length=256)
    transcript: str | None = Field(default=None, max_length=20000)
    email_body: str | None = Field(default=None, max_length=20000)
    conversation_history: list[AkioConversationTurn] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("customer_ref")
    @classmethod
    def reject_obvious_raw_pii_customer_ref(cls, value: str | None) -> str | None:
        if value and any(marker in value for marker in ("@", "+", " ")):
            raise ValueError("customer_ref_must_be_opaque")
        return value

    def business_text(self) -> str:
        parts: list[str] = []
        if self.transcript:
            parts.append(self.transcript)
        if self.email_body and self.email_body not in parts:
            parts.append(self.email_body)
        for turn in self.conversation_history[-20:]:
            if turn.text:
                parts.append(f"{turn.speaker}: {turn.text}")
        return "\n".join(parts).strip()


class AkioAdvisorCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: AkioCardType
    severity: AkioSeverity = "info"
    title: str = Field(..., min_length=1, max_length=140)
    content: str = Field(..., min_length=1, max_length=2000)
    actions: list[str] = Field(default_factory=list)
    source: Literal["akio", "arthus", "sofia", "human", "rag"] = "sofia"
    blocked: bool = False


class AkioCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: AkioCommandName
    interaction_id: str = Field(..., min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=1000)
    idempotency_key: str = Field(..., min_length=8, max_length=256)
