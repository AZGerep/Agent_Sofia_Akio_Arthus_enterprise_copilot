"""GEREP Sofia production API gateway."""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response, Security, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.agents.cognitive_hub import ZenithSupervisor as GerepCognitiveHub
from src.agents.cognitive_hub import hash_user_id
from src.domain import list_integration_patterns, recommend_integration_patterns
from src.api import akio_arthus, akio_gateway, enterprise_workflow, feedback, health, metrics, multimodal, realtime, review_queue, voice_assist
from src.utils.config import get_settings
from src.utils.conversation_store import delete_user_data as delete_user_records
from src.utils.conversation_store import export_user_data as export_user_records
from src.utils.conversation_store import register_conversation
from src.utils.logging_config import setup_logging
from src.utils.security import AuthContext, rate_limiter, require_auth

settings = get_settings()
setup_logging()
logger = logging.getLogger("gerep_api")

app = FastAPI(
    title="GEREP Cognitive Hub (Sofia)",
    description="Enterprise-grade AI Agent for insurance management",
    version="1.1.1",
    docs_url="/docs" if settings.expose_api_docs else None,
    redoc_url="/redoc" if settings.expose_api_docs else None,
    openapi_url="/openapi.json" if settings.expose_api_docs else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID", "X-Correlation-ID"],
)

# Routers. Sensitive endpoints inside routers declare auth dependencies.
app.include_router(feedback.router, prefix="/api")
app.include_router(review_queue.router, prefix="/api")
app.include_router(health.router)
app.include_router(metrics.router, tags=["monitoring"])
app.include_router(multimodal.router, prefix="/api", tags=["Multimodal"])
app.include_router(voice_assist.router, prefix="/api")
app.include_router(akio_arthus.router, prefix="/api")
app.include_router(akio_gateway.router, prefix="/api")
app.include_router(enterprise_workflow.router, prefix="/api")
app.include_router(realtime.sse_router, prefix="/events", tags=["realtime"])


class ChatRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=128, description="Business/user identifier, hashed before storage")
    query: str = Field(..., min_length=1, max_length=settings.max_query_length)
    thread_id: Optional[str] = Field(None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    citations: list[str] = []
    status: str = "success"
    classification: dict[str, Any] = Field(default_factory=dict)
    retrieval_diagnostics: dict[str, Any] = Field(default_factory=dict)
    groundedness: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = []


class IntegrationRecommendationRequest(BaseModel):
    use_case: str = Field(..., min_length=3, max_length=2000)
    channels: list[str] = Field(default_factory=list, description="Target consumers/channels: portail, back-office, Akio, batch, etc.")
    systems: list[str] = Field(default_factory=list, description="Target technical boundaries: Azure AI Search, Akio, Fabric, Foundry, MCP, Context7, etc.")
    needs_realtime: bool = False
    writes_allowed: bool = False
    has_human_review: bool = True
    maturity: str = Field("staging", pattern="^(demo|staging|production)$")
    top_k: int = Field(5, ge=1, le=10)


class IntegrationRecommendationResponse(BaseModel):
    use_case: str
    maturity: str
    classification: dict[str, Any]
    recommended_patterns: list[dict[str, Any]]
    architecture_guardrails: list[str]


@app.on_event("startup")
async def startup_event() -> None:
    config_errors = settings.validate_for_startup()
    if config_errors:
        raise RuntimeError("Invalid production configuration: " + "; ".join(config_errors))
    app.state.hub = GerepCognitiveHub()
    logger.info("Sofia API started in environment=%s auth_mode=%s", settings.environment, settings.auth_mode)


@app.on_event("shutdown")
async def shutdown_event_handler() -> None:
    from src.utils.semantic_cache import get_semantic_cache
    try:
        cache = get_semantic_cache()
        cache.close()
        logger.info("Semantic cache closed")
    except Exception as e:
        logger.warning(f"Error closing semantic cache: {e}")
    hub = getattr(app.state, "hub", None)
    if hub and getattr(hub, "semantic_cache", None):
        hub.semantic_cache.close()
    logger.info("Sofia API stopped")


async def get_hub(request: Request) -> GerepCognitiveHub:
    hub = getattr(request.app.state, "hub", None)
    if hub is None:
        hub = GerepCognitiveHub()
        request.app.state.hub = hub
    return hub


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.correlation_id = correlation_id
    request.state.request_id = request_id

    # Lightweight rate limit by API key/client IP. APIM/Front Door remains the production authority.
    client_key = request.headers.get("X-API-Key") or (request.client.host if request.client else "unknown")
    allowed, remaining, limit = rate_limiter.check(client_key)
    if not allowed and request.url.path not in settings.public_paths:
        return Response(status_code=status.HTTP_429_TOO_MANY_REQUESTS, content='{"detail":"rate_limit_exceeded"}', media_type="application/json")

    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    response.headers["X-Request-ID"] = request_id
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/api/integration/patterns")
async def get_integration_patterns(auth: AuthContext = Security(require_auth)):
    """List connector-free enterprise integration patterns for Sofia."""
    return {"patterns": list_integration_patterns()}


@app.post("/api/integration/recommendation", response_model=IntegrationRecommendationResponse)
async def recommend_integration(
    request: IntegrationRecommendationRequest,
    auth: AuthContext = Security(require_auth),
):
    """Recommend how Sofia should be embedded for a concrete use case.

    This is architecture intelligence, not connector execution. It helps decide
    whether Sofia should be an API, Akio sidecar, RAG service, review gate, MCP
    server, Foundry agent layer, batch worker or evaluation loop.
    """
    return recommend_integration_patterns(
        request.use_case,
        channels=request.channels,
        systems=request.systems,
        needs_realtime=request.needs_realtime,
        writes_allowed=request.writes_allowed,
        has_human_review=request.has_human_review,
        maturity=request.maturity,
        top_k=request.top_k,
    )


@app.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    hub: GerepCognitiveHub = Depends(get_hub),
    auth: AuthContext = Security(require_auth),
):
    thread_id = request.thread_id or str(uuid.uuid4())
    user_hash = hash_user_id(request.user_id)
    metadata = {k: v for k, v in request.metadata.items() if k in {"dnis", "ivr", "channel", "locale"}}
    await register_conversation(thread_id, user_hash, {"auth_subject": auth.subject, "created_via": "chat"})

    logger.info("Received chat request thread=%s subject=%s", thread_id, auth.subject)
    config = {"configurable": {"thread_id": thread_id}}
    result = await hub.run(request.query, config=config, user_id_hash=user_hash, metadata=metadata)

    analysis = result.get("analysis", "Je n'ai pas pu générer de réponse.")
    citations = sorted(set(re.findall(r"\[Source:\s*(.*?)\]", analysis)))
    status_value = "pending_approval" if result.get("waiting_for_approval") else "success"

    return ChatResponse(
        thread_id=thread_id,
        reply=analysis,
        citations=citations,
        status=status_value,
        classification=result.get("classification", {}),
        retrieval_diagnostics=result.get("retrieval_diagnostics", {}),
        groundedness=result.get("groundedness", {}),
        errors=result.get("errors", []),
    )


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "Sofia Gateway", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.delete("/user/{user_id}/data")
async def delete_user_data(user_id: str, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("admin", "privacy", "dpo")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="privacy_role_required")
    user_hash = hash_user_id(user_id)
    deleted = await delete_user_records(user_hash)
    return {"status": "deleted", "user_id_hash": user_hash, **deleted, "deleted_at": datetime.now(timezone.utc).isoformat()}


@app.get("/user/{user_id}/export")
async def export_user_data(user_id: str, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("admin", "privacy", "dpo")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="privacy_role_required")
    return await export_user_records(hash_user_id(user_id))


app.add_api_websocket_route("/ws/chat", realtime.websocket_chat)
app.add_api_websocket_route("/ws/voice-assist", voice_assist.websocket_voice_assist)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
