"""User feedback collection routes."""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Security, status

from src.mcp_connectors.fabric import FabricConnector
from src.schemas.feedback import FeedbackRecord, FeedbackRequest, FeedbackResponse
from src.services.feedback_labeler import get_feedback_labeler
from src.utils.conversation_store import conversation_exists, feedback_store
from src.utils.security import AuthContext, require_auth

router = APIRouter(prefix="/feedback", tags=["Feedback"])
logger = logging.getLogger(__name__)
_feedback_store: dict[str, FeedbackRecord] = {}


async def _validate_conversation_exists(conversation_id: str) -> bool:
    return await conversation_exists(conversation_id)


@router.post("", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(request: FeedbackRequest, auth: AuthContext = Security(require_auth)):
    if not await _validate_conversation_exists(request.conversation_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Conversation {request.conversation_id} not found")

    feedback_id = str(uuid.uuid4())
    record = FeedbackRecord(
        id=feedback_id,
        conversation_id=request.conversation_id,
        turn_index=request.turn_index,
        rating=request.rating,
        comment=request.comment,
        created_at=request.timestamp or datetime.utcnow(),
    )

    label_result = await get_feedback_labeler().label_feedback(request.rating, request.comment)
    record.quality_score = label_result.quality_score
    record.sentiment = label_result.sentiment
    record.intent = label_result.suggested_intent
    record.label_status = "needs_review" if label_result.needs_review else "auto-labeled"

    _feedback_store[feedback_id] = record
    await feedback_store.upsert(feedback_id, record.model_dump(mode="json"))

    if os.getenv("FABRIC_FEEDBACK_ENABLED", "false").lower() in {"1", "true", "yes"}:
        connector = FabricConnector({})
        try:
            await connector.write({
                "source": "FeedbackAPI",
                "interaction_id": feedback_id,
                "content": record.model_dump(mode="json"),
            })
        finally:
            await connector.close()

    logger.info("Feedback stored id=%s conversation=%s subject=%s", feedback_id, request.conversation_id, auth.subject)
    return FeedbackResponse(
        id=feedback_id,
        status="stored",
        label_status=record.label_status,
        quality_score=record.quality_score,
        created_at=record.created_at,
    )


@router.get("/{feedback_id}", response_model=FeedbackResponse)
async def get_feedback(feedback_id: str, auth: AuthContext = Security(require_auth)):
    record = _feedback_store.get(feedback_id)
    if record is None:
        raw = await feedback_store.get(feedback_id)
        if raw:
            record = FeedbackRecord(**raw)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Feedback {feedback_id} not found")
    return FeedbackResponse(
        id=record.id,
        status="retrieved",
        label_status=record.label_status,
        quality_score=record.quality_score,
        created_at=record.created_at,
    )


async def load_feedback_records() -> dict[str, FeedbackRecord]:
    records = {item["id"]: FeedbackRecord(**item) for item in await feedback_store.values() if isinstance(item, dict) and item.get("id")}
    records.update(_feedback_store)
    return records


def get_feedback_store() -> dict[str, FeedbackRecord]:
    """Backward-compatible in-memory view used by legacy code/tests."""
    return _feedback_store
