"""Server-side human review lifecycle for risky Sofia decisions."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ReviewStatus(str, Enum):
    CREATED = "created"
    ASSIGNED = "assigned"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"
    CLOSED = "closed"
    EXPIRED = "expired"


class ReviewAction(str, Enum):
    ASSIGN = "assign"
    START = "start"
    APPROVE = "approve"
    REJECT = "reject"
    EDIT_REQUIRED = "edit_required"
    CLOSE = "close"
    EXPIRE = "expire"

TERMINAL_STATUSES = {ReviewStatus.APPROVED, ReviewStatus.REJECTED, ReviewStatus.CLOSED, ReviewStatus.EXPIRED}

ALLOWED_TRANSITIONS = {
    (ReviewStatus.CREATED, ReviewAction.ASSIGN): ReviewStatus.ASSIGNED,
    (ReviewStatus.CREATED, ReviewAction.START): ReviewStatus.IN_REVIEW,
    (ReviewStatus.ASSIGNED, ReviewAction.START): ReviewStatus.IN_REVIEW,
    (ReviewStatus.IN_REVIEW, ReviewAction.APPROVE): ReviewStatus.APPROVED,
    (ReviewStatus.IN_REVIEW, ReviewAction.REJECT): ReviewStatus.REJECTED,
    (ReviewStatus.IN_REVIEW, ReviewAction.EDIT_REQUIRED): ReviewStatus.EDITED,
    (ReviewStatus.EDITED, ReviewAction.APPROVE): ReviewStatus.APPROVED,
    (ReviewStatus.EDITED, ReviewAction.REJECT): ReviewStatus.REJECTED,
    (ReviewStatus.APPROVED, ReviewAction.CLOSE): ReviewStatus.CLOSED,
    (ReviewStatus.REJECTED, ReviewAction.CLOSE): ReviewStatus.CLOSED,
    (ReviewStatus.CREATED, ReviewAction.EXPIRE): ReviewStatus.EXPIRED,
    (ReviewStatus.ASSIGNED, ReviewAction.EXPIRE): ReviewStatus.EXPIRED,
    (ReviewStatus.IN_REVIEW, ReviewAction.EXPIRE): ReviewStatus.EXPIRED,
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ReviewLifecycleState:
    ticket_id: str
    decision_id: str
    status: ReviewStatus = ReviewStatus.CREATED
    required: bool = True
    assigned_to_hash: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "decision_id": self.decision_id,
            "status": self.status.value,
            "required": self.required,
            "assigned_to_hash": self.assigned_to_hash,
            "events": self.events,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ReviewLifecycleState":
        return cls(
            ticket_id=str(payload["ticket_id"]),
            decision_id=str(payload["decision_id"]),
            status=ReviewStatus(payload.get("status", ReviewStatus.CREATED.value)),
            required=bool(payload.get("required", True)),
            assigned_to_hash=payload.get("assigned_to_hash"),
            events=list(payload.get("events") or []),
            created_at=str(payload.get("created_at") or now_iso()),
            updated_at=str(payload.get("updated_at") or now_iso()),
        )


def action_from_human_decision(decision_value: str) -> ReviewAction:
    if decision_value == "approve":
        return ReviewAction.APPROVE
    if decision_value == "reject":
        return ReviewAction.REJECT
    if decision_value == "edit_required":
        return ReviewAction.EDIT_REQUIRED
    raise ValueError("unknown_human_review_decision")


def transition_review_state(
    state: ReviewLifecycleState,
    *,
    action: ReviewAction,
    actor_hash: str,
    reason: str = "",
    quality_gate: dict[str, Any] | None = None,
) -> ReviewLifecycleState:
    if state.status in TERMINAL_STATUSES and action != ReviewAction.CLOSE:
        raise ValueError("review_ticket_already_terminal")
    key = (state.status, action)
    if key not in ALLOWED_TRANSITIONS:
        raise ValueError(f"invalid_review_transition:{state.status.value}->{action.value}")
    if action == ReviewAction.APPROVE and quality_gate and quality_gate.get("status") == "fail":
        raise ValueError("quality_gate_failed_after_human_edit")
    next_status = ALLOWED_TRANSITIONS[key]
    event = {
        "review_lifecycle_event_id": str(uuid.uuid4()),
        "from": state.status.value,
        "to": next_status.value,
        "action": action.value,
        "actor_hash": actor_hash,
        "reason": reason[:1000],
        "quality_gate": quality_gate or {},
        "created_at": now_iso(),
    }
    state.status = next_status
    state.events.append(event)
    state.updated_at = event["created_at"]
    return state
