"""
Feedback labeling service using LLM for automatic classification.
Provides quality scoring, sentiment analysis, and intent detection.
"""
import logging
from typing import Optional
from pydantic import BaseModel, Field
from src.utils.azure_secrets import secret_manager
from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import azure_openai_auth_plan

logger = logging.getLogger(__name__)

# Confidence threshold for human review
CONFIDENCE_THRESHOLD = 0.7


class LabelResult(BaseModel):
    """Result of feedback labeling."""
    quality_score: float = Field(..., ge=0, le=1, description="Quality score 0-1")
    sentiment: str = Field(..., description="Sentiment: positive/neutral/negative")
    suggested_intent: str = Field(..., description="Suggested user intent")
    needs_review: bool = Field(..., description="Whether human review is needed")


class FeedbackLabeler:
    """
    LLM-based feedback classifier for RLHF pipeline.
    Uses Azure OpenAI to analyze feedback and assign quality scores.
    """

    def __init__(self):
        self._client = None
        self.settings = get_settings()
        self._use_mock = self.settings.allow_dev_fallbacks and not self.settings.is_production

    async def _get_client(self):
        """Lazy init LLM client."""
        if self._client is None:
            try:
                from openai import AsyncAzureOpenAI
                endpoint = await secret_manager.get_secret("OPENAI-ENDPOINT", self.settings.azure_openai_endpoint)
                if self.settings.use_managed_identity_for_azure_openai:
                    from src.infrastructure.azure_openai_factory import _token_provider
                    self._client = AsyncAzureOpenAI(
                        azure_ad_token_provider=_token_provider(),
                        azure_endpoint=endpoint,
                        api_version=self.settings.azure_openai_api_version,
                    )
                else:
                    api_key = await secret_manager.get_secret("OPENAI-API-KEY", self.settings.azure_openai_api_key)
                    self._client = AsyncAzureOpenAI(
                        api_key=api_key,
                        azure_endpoint=endpoint,
                        api_version=self.settings.azure_openai_api_version,
                    )
            except Exception:
                logger.exception("Could not initialize feedback labeling LLM client")
                if self.settings.is_production:
                    raise
                self._use_mock = True
        return self._client

    async def label_feedback(
        self,
        rating: int,
        comment: Optional[str] = None
    ) -> LabelResult:
        """
        Analyze feedback and return classification.
        
        Args:
            rating: User rating 1-5
            comment: Optional user comment
            
        Returns:
            LabelResult with quality_score, sentiment, intent
        """
        if self._use_mock:
            fallback = await self._mock_label(rating, comment)
            fallback.needs_review = True
            return fallback

        return await self._llm_label(rating, comment)

    async def _mock_label(
        self,
        rating: int,
        comment: Optional[str] = None
    ) -> LabelResult:
        """Mock labeling based on rating heuristics."""
        # Simple heuristic for mock mode
        if rating >= 4:
            sentiment = "positive"
            quality_score = 0.8 + (rating - 4) * 0.1
        elif rating == 3:
            sentiment = "neutral"
            quality_score = 0.5
        else:
            sentiment = "negative"
            quality_score = 0.3 + (rating - 1) * 0.1
        
        # Analyze comment if provided
        if comment:
            comment_lower = comment.lower()
            if any(word in comment_lower for word in ["excellent", "great", "perfect", "thank"]):
                quality_score = min(1.0, quality_score + 0.1)
                sentiment = "positive"
            elif any(word in comment_lower for word in ["bad", "terrible", "worst", "useless"]):
                quality_score = max(0.0, quality_score - 0.1)
                sentiment = "negative"
        
        # Determine intent from comment
        suggested_intent = self._extract_intent(rating, comment)
        
        needs_review = quality_score < CONFIDENCE_THRESHOLD
        
        return LabelResult(
            quality_score=round(quality_score, 2),
            sentiment=sentiment,
            suggested_intent=suggested_intent,
            needs_review=needs_review
        )

    async def _llm_label(
        self,
        rating: int,
        comment: Optional[str] = None
    ) -> LabelResult:
        """Real LLM-based labeling."""
        client = await self._get_client()
        if not client:
            fallback = await self._mock_label(rating, comment)
            fallback.needs_review = True
            return fallback
        
        # Build prompt
        prompt = f"""Analyze this user feedback and classify:

Rating: {rating}/5 stars
Comment: {comment or 'No comment'}

Provide a JSON response with:
- quality_score: float 0-1
- sentiment: positive|neutral|negative
- suggested_intent: brief one-line intent description
"""
        try:
            response = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=200
            )
            
            # Parse JSON response
            import json
            content = response.choices[0].message.content
            # Extract JSON from response
            json_start = content.find('{')
            json_end = content.rfind('}') + 1
            if json_start >= 0 and json_end > json_start:
                result = json.loads(content[json_start:json_end])
                needs_review = result.get("quality_score", 1.0) < CONFIDENCE_THRESHOLD
                return LabelResult(
                    quality_score=result.get("quality_score", 0.5),
                    sentiment=result.get("sentiment", "neutral"),
                    suggested_intent=result.get("suggested_intent", ""),
                    needs_review=needs_review
                )
        except Exception:
            logger.exception("LLM labeling failed")
            if self.settings.is_production:
                raise

        fallback = await self._mock_label(rating, comment)
        fallback.needs_review = True
        return fallback

    def _extract_intent(self, rating: int, comment: Optional[str]) -> str:
        """Extract suggested intent from rating/comment."""
        if not comment:
            if rating >= 4:
                return "satisfaction"
            elif rating == 3:
                return "neutral_feedback"
            else:
                return "dissatisfaction"
        
        comment_lower = comment.lower()
        
        # Simple keyword matching
        if any(w in comment_lower for w in ["price", "cost", "expensive", "cher"]):
            return "pricing_inquiry"
        elif any(w in comment_lower for w in ["coverage", "garantie", "assurance"]):
            return "coverage_question"
        elif any(w in comment_lower for w in ["remboursement", "refund", "prise"]):
            return "reimbursement_request"
        elif any(w in comment_lower for w in ["contrat", "contract", "offre"]):
            return "contract_inquiry"
        elif any(w in comment_lower for w in [" Délai", "delay", "temps"]):
            return "delay_complaint"
        else:
            return "general_feedback"


# Global instance
_labeler: Optional[FeedbackLabeler] = None


def get_feedback_labeler() -> FeedbackLabeler:
    """Get singleton feedback labeler."""
    global _labeler
    if _labeler is None:
        _labeler = FeedbackLabeler()
    return _labeler