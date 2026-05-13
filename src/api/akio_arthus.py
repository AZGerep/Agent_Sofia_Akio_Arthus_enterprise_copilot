"""Akio + Arthus advisor context API.

This router is intentionally connector-agnostic. Akio webhooks, call-center UI,
or a future connector can post a normalized interaction. Arthus facts are
not accepted on this public route; only a server-side adapter may provide them.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Security
from pydantic import BaseModel, ConfigDict, Field

from src.domain.akio_arthus_context import AKIO_ARTHUS_PLAYBOOKS, build_akio_arthus_advisor_context
from src.utils.security import AuthContext, require_auth

router = APIRouter(prefix="/akio-arthus", tags=["Akio + Arthus"])


class AkioArthusAdvisorContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    akio_interaction: dict[str, Any] = Field(
        ...,
        description="Akio interaction/webhook payload: id, channel, transcript/body, queue and opaque customer ref.",
    )


class AkioArthusAdvisorContextResponse(BaseModel):
    interaction: dict[str, Any]
    classification: dict[str, Any]
    sentiment: dict[str, Any]
    arthus_lookup_plan: dict[str, Any]
    arthus_facts: list[dict[str, Any]]
    advisor_tips: list[dict[str, Any]]
    akio_actions: list[dict[str, Any]]
    can_answer_now: bool
    safe_answer_strategy: str


@router.post("/advisor-context", response_model=AkioArthusAdvisorContextResponse)
async def build_advisor_context(
    request: AkioArthusAdvisorContextRequest,
    auth: AuthContext = Security(require_auth),
):
    payload = {"akio_interaction": request.akio_interaction}
    return build_akio_arthus_advisor_context(payload, trust_arthus_facts=False).to_dict()


@router.get("/playbooks")
async def list_akio_arthus_playbooks(auth: AuthContext = Security(require_auth)):
    return {
        "principles": [
            "Akio is the interaction layer: channel, transcript, queue, contact history and advisor UI.",
            "Arthus is the system of record: member, policy, coverage, claims and retirement/providence facts.",
            "Sofia must never infer Arthus facts from an Akio transcript.",
            "Any individual status, reimbursement amount, complaint or regulated advice requires verification/human guardrail.",
        ],
        "playbooks": AKIO_ARTHUS_PLAYBOOKS,
    }
