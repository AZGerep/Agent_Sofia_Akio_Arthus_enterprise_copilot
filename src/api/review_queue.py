"""Human review queue for feedback labels."""
from __future__ import annotations

import csv
import io
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Security, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.api.feedback import load_feedback_records
from src.schemas.feedback import FeedbackRecord
from src.utils.conversation_store import feedback_store
from src.utils.security import AuthContext, require_roles

router = APIRouter(prefix="/review-queue", tags=["Review"])
logger = logging.getLogger(__name__)


class ReviewUpdateRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|reject|correct)$")
    corrected_intent: Optional[str] = None
    corrected_sentiment: Optional[str] = None
    corrected_quality_score: Optional[float] = Field(None, ge=0, le=1)


class ReviewResponse(BaseModel):
    feedback_id: str
    status: str
    label_status: str


@router.get("", response_model=list[FeedbackRecord])
async def list_pending_reviews(
    status_filter: str = "needs_review",
    limit: int = Query(20, ge=1, le=200),
    auth: AuthContext = Security(require_roles("reviewer", "admin")),
):
    store = await load_feedback_records()
    return [record for record in store.values() if record.label_status == status_filter][:limit]


@router.get("/export")
async def export_labels(
    format: str = Query("json", pattern="^(json|csv)$"),
    auth: AuthContext = Security(require_roles("reviewer", "admin")),
):
    store = await load_feedback_records()
    exportable = [record for record in store.values() if record.label_status in ("approved", "auto-labeled")]

    if format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["id", "conversation_id", "turn_index", "rating", "comment", "intent", "quality_score", "sentiment", "label_status"])
        for record in exportable:
            writer.writerow([
                record.id,
                record.conversation_id,
                record.turn_index,
                record.rating,
                record.comment or "",
                record.intent or "",
                record.quality_score if record.quality_score is not None else "",
                record.sentiment or "",
                record.label_status,
            ])
        return Response(content=buffer.getvalue(), media_type="text/csv")

    return {"export_count": len(exportable), "format": "json", "records": [r.model_dump(mode="json") for r in exportable]}


@router.patch("/{feedback_id}", response_model=ReviewResponse)
async def update_review(
    feedback_id: str,
    request: ReviewUpdateRequest,
    auth: AuthContext = Security(require_roles("reviewer", "admin")),
):
    store = await load_feedback_records()
    if feedback_id not in store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Feedback {feedback_id} not found")

    record = store[feedback_id]
    if request.action == "approve":
        record.label_status = "approved"
    elif request.action == "reject":
        record.label_status = "rejected"
    elif request.action == "correct":
        if not request.corrected_intent and not request.corrected_sentiment and request.corrected_quality_score is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Must provide at least one correction field")
        if request.corrected_intent:
            record.intent = request.corrected_intent
        if request.corrected_sentiment:
            record.sentiment = request.corrected_sentiment
        if request.corrected_quality_score is not None:
            record.quality_score = request.corrected_quality_score
        record.label_status = "approved"

    await feedback_store.upsert(record.id, record.model_dump(mode="json"))
    logger.info("Review updated id=%s status=%s subject=%s", feedback_id, record.label_status, auth.subject)
    return ReviewResponse(feedback_id=feedback_id, status="updated", label_status=record.label_status)


@router.get("/stats")
async def get_review_stats(auth: AuthContext = Security(require_roles("reviewer", "admin"))):
    store = await load_feedback_records()
    by_status: dict[str, int] = {}
    for record in store.values():
        by_status[record.label_status] = by_status.get(record.label_status, 0) + 1
    return {"total": len(store), "by_status": by_status}
