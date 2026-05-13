"""
Pydantic schemas for user feedback collection (RLHF pipeline).
"""
import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


class FeedbackRequest(BaseModel):
    """Schema for incoming feedback from users."""
    conversation_id: str = Field(..., description="UUID of the conversation thread")
    rating: int = Field(..., ge=1, le=5, description="Rating from 1-5 stars")
    comment: Optional[str] = Field(None, description="Optional user comment")
    turn_index: int = Field(..., ge=0, description="Index of the conversation turn")
    timestamp: Optional[datetime] = Field(default_factory=datetime.utcnow)

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, v: str) -> str:
        """Validate conversation_id is a valid UUID."""
        try:
            uuid.UUID(v)
        except ValueError:
            raise ValueError("conversation_id must be a valid UUID")
        return v

    @field_validator("rating")
    @classmethod
    def validate_rating(cls, v: int) -> int:
        """Validate rating is between 1 and 5."""
        if not 1 <= v <= 5:
            raise ValueError("rating must be between 1 and 5")
        return v


class FeedbackResponse(BaseModel):
    """Schema for feedback API response."""
    id: str = Field(..., description="Unique identifier for this feedback record")
    status: str = Field(..., description="Status of the feedback storage")
    label_status: Optional[str] = Field(None, description="Labeling status: auto-labeled, needs-review, approved")
    quality_score: Optional[float] = Field(None, ge=0, le=1, description="LLM-assigned quality score")
    created_at: datetime = Field(default_factory=datetime.utcnow)


class FeedbackRecord(BaseModel):
    """Full feedback record stored in Fabric."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    conversation_id: str
    turn_index: int
    rating: int
    comment: Optional[str] = None
    intent: Optional[str] = None
    quality_score: Optional[float] = None
    sentiment: Optional[str] = None
    label_status: str = "pending"
    created_at: datetime = Field(default_factory=datetime.utcnow)