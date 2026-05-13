"""Akio webhook/cockpit contract endpoints for Sofia.

These endpoints are connector contracts. They do not call the real Akio API yet;
they return normalized interaction, advisor cards and idempotent commands that a
future Akio connector can execute.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Security
from pydantic import BaseModel, ConfigDict, Field

from src.domain.enterprise_orchestrator import SofiaAudience
from src.integrations.akio.webhook_handler import handle_akio_event
from src.integrations.akio.mapper import map_akio_event_to_canonical
from src.utils.security import AuthContext, require_auth

router = APIRouter(prefix="/akio", tags=["Akio Gateway"])


class AkioWebhookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience: SofiaAudience = SofiaAudience.ADVISOR
    event: dict[str, Any] = Field(..., description="Raw or canonical Akio event payload")


@router.post("/webhook/preview")
async def preview_akio_webhook(request: AkioWebhookRequest, auth: AuthContext = Security(require_auth)):
    """Normalize an Akio event and return Sofia's advisor commands without side effects."""
    # Any authenticated advisor/backoffice/operator may preview. Consumer mode is
    # accepted for channel simulation but never receives hidden advisor-only data.
    if request.audience != SofiaAudience.CONSUMER and not auth.has_role(("advisor", "backoffice", "admin", "ops", "ai_operator")):
        from fastapi import HTTPException, status

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="akio_preview_role_required")
    return handle_akio_event(request.event, audience=request.audience)


@router.post("/normalize")
async def normalize_akio_payload(event: dict[str, Any], auth: AuthContext = Security(require_auth)):
    """Expose only the canonical Akio mapping for connector development tests."""
    return {"canonical_interaction": map_akio_event_to_canonical(event).model_dump()}
