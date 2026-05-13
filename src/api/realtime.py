"""Real-time communication module: WebSocket + SSE endpoints."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict
from typing import Any, AsyncGenerator, Literal

from fastapi import APIRouter, HTTPException, Query, Security, WebSocket, WebSocketDisconnect, status
try:
    from sse_starlette import EventSourceResponse
except Exception:  # pragma: no cover - optional dependency fallback for local contract tests
    from fastapi.responses import StreamingResponse

    class EventSourceResponse(StreamingResponse):
        def __init__(self, content, *args, **kwargs):
            async def encode_events():
                async for event in content:
                    if isinstance(event, dict):
                        event_type = event.get("event", "message")
                        data = event.get("data", "")
                        yield f"event: {event_type}\ndata: {data}\n\n".encode("utf-8")
                    else:
                        yield f"data: {event}\n\n".encode("utf-8")
            super().__init__(encode_events(), media_type="text/event-stream", *args, **kwargs)

from src.utils.config import get_settings
from src.utils.conversation_store import ensure_thread_owner
from src.utils.security import AuthContext, authenticate_websocket_headers, require_auth

logger = logging.getLogger(__name__)

MessageType = Literal["message", "chunk", "done", "error"]
router = APIRouter()
sse_router = APIRouter()
WS_RATE_LIMIT = 100


class RateLimiter:
    """Token bucket-ish rate limiter for WebSocket messages."""

    def __init__(self, max_requests: int = WS_RATE_LIMIT, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, list[float]] = defaultdict(list)

    def check_rate_limit(self, user_id: str) -> bool:
        now = time.time()
        self._requests[user_id] = [ts for ts in self._requests[user_id] if now - ts < self.window_seconds]
        if len(self._requests[user_id]) >= self.max_requests:
            return False
        self._requests[user_id].append(now)
        return True


class ConnectionManager:
    """Manages active WebSocket connections per thread_id."""

    def __init__(self, max_connections: int = 100):
        self.active_connections: dict[str, set[WebSocket]] = {}
        self.max_connections = max_connections
        self._rate_limiter = RateLimiter(WS_RATE_LIMIT)

    async def connect(self, websocket: WebSocket, thread_id: str, subject: str) -> bool:
        if not self._rate_limiter.check_rate_limit(subject):
            await websocket.close(code=1008)
            logger.warning("WebSocket rate limit exceeded subject=%s", subject)
            return False

        await websocket.accept()
        if thread_id not in self.active_connections:
            self.active_connections[thread_id] = set()
        if len(self.active_connections[thread_id]) >= self.max_connections:
            await websocket.send_json({"type": "error", "content": "max_connections_reached", "thread_id": thread_id})
            await websocket.close(code=1013)
            return False
        self.active_connections[thread_id].add(websocket)
        logger.info("WebSocket connected thread=%s subject=%s", thread_id, subject)
        await websocket.send_json({"type": "message", "content": "Connected", "thread_id": thread_id})
        return True

    def disconnect(self, websocket: WebSocket, thread_id: str) -> None:
        if thread_id in self.active_connections:
            self.active_connections[thread_id].discard(websocket)
            if not self.active_connections[thread_id]:
                del self.active_connections[thread_id]
        logger.info("WebSocket disconnected thread=%s", thread_id)

    async def send_chunk(self, thread_id: str, content: str, citations: list[str] | None = None) -> None:
        await self._broadcast(thread_id, {"type": "chunk", "content": content, "thread_id": thread_id, "citations": citations or []})

    async def send_done(self, thread_id: str) -> None:
        await self._broadcast(thread_id, {"type": "done", "content": "", "thread_id": thread_id})

    async def send_error(self, thread_id: str, error_code: str) -> None:
        await self._broadcast(thread_id, {"type": "error", "content": error_code, "thread_id": thread_id})

    async def _broadcast(self, thread_id: str, message: dict[str, Any]) -> None:
        dead_connections: set[WebSocket] = set()
        for ws in list(self.active_connections.get(thread_id, set())):
            try:
                await ws.send_json(message)
            except Exception:
                dead_connections.add(ws)
        for ws in dead_connections:
            self.disconnect(ws, thread_id)


connection_manager = ConnectionManager(max_connections=100)
CHUNK_TRIGGER_LENGTH = 100


class ChunkBuffer:
    """Buffer for accumulating chunks before flushing."""

    def __init__(self, trigger_length: int = CHUNK_TRIGGER_LENGTH):
        self.buffer = ""
        self.trigger_length = trigger_length

    async def flush(self, thread_id: str) -> str | None:
        if len(self.buffer) >= self.trigger_length:
            flush_at = self.trigger_length
            for i, char in enumerate(self.buffer[: self.trigger_length]):
                if char in ".!?":
                    flush_at = i + 1
                    break
            chunk = self.buffer[:flush_at]
            self.buffer = self.buffer[flush_at:].lstrip()
            return chunk
        return None

    def add(self, text: str) -> None:
        self.buffer += text

    def flush_all(self) -> str:
        content = self.buffer
        self.buffer = ""
        return content


async def stream_hub_response(query: str, thread_id: str) -> AsyncGenerator[str, None]:
    """Stream response from cognitive hub as chunks without leaking raw exceptions to clients."""
    try:
        from src.agents.cognitive_hub import ZenithSupervisor

        hub = ZenithSupervisor()
        config = {"configurable": {"thread_id": thread_id}}
        if hasattr(hub, "stream_run"):
            async for chunk in hub.stream_run(query, config):
                yield chunk
        else:
            result = await hub.run(query, config=config)
            reply = result.get("analysis", "")
            for i in range(0, len(reply), CHUNK_TRIGGER_LENGTH):
                yield reply[i : i + CHUNK_TRIGGER_LENGTH]
    except Exception:
        logger.exception("Error streaming response")
        yield "Je suis désolée, un incident technique empêche le streaming de la réponse."


@router.websocket("/chat")
async def websocket_chat(websocket: WebSocket):
    """WebSocket endpoint for real-time chat."""
    thread_id = websocket.query_params.get("thread_id") or str(uuid.uuid4())
    settings = get_settings()
    try:
        auth = authenticate_websocket_headers(websocket.headers, websocket.query_params)
    except HTTPException:
        await websocket.close(code=1008)
        return

    try:
        await ensure_thread_owner(thread_id, auth.subject, allow_create=True)
    except PermissionError:
        await websocket.close(code=1008)
        return

    if not await connection_manager.connect(websocket, thread_id, auth.subject):
        return

    chunk_buffer = ChunkBuffer()
    try:
        while True:
            data = await websocket.receive_text()
            if len(data.encode("utf-8")) > settings.max_ws_message_bytes:
                await connection_manager.send_error(thread_id, "message_too_large")
                continue
            try:
                message = json.loads(data)
                query = str(message.get("query", ""))
            except json.JSONDecodeError:
                query = data
            if not query.strip():
                continue
            async for chunk in stream_hub_response(query, thread_id):
                chunk_buffer.add(chunk)
                flushed = await chunk_buffer.flush(thread_id)
                if flushed:
                    await connection_manager.send_chunk(thread_id, flushed)
            remaining = chunk_buffer.flush_all()
            if remaining:
                await connection_manager.send_chunk(thread_id, remaining)
            await connection_manager.send_done(thread_id)
    except WebSocketDisconnect:
        connection_manager.disconnect(websocket, thread_id)
    except Exception:
        logger.exception("WebSocket error")
        await connection_manager.send_error(thread_id, "websocket_processing_error")
        connection_manager.disconnect(websocket, thread_id)


_sse_subscriptions: dict[str, dict[str, Any]] = {}


@sse_router.get("/chat")
async def sse_chat(
    thread_id: str = Query(default=None),
    auth: AuthContext = Security(require_auth),
):
    """SSE endpoint for Server-Sent Events fallback."""
    thread_id = thread_id or str(uuid.uuid4())
    try:
        await ensure_thread_owner(thread_id, auth.subject, allow_create=True)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="thread_forbidden") from exc

    async def event_generator() -> AsyncGenerator[dict[str, Any] | str, None]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        _sse_subscriptions[thread_id] = {"queue": queue, "connected": True, "subject": auth.subject}
        try:
            yield {"event": "message", "data": "Connected"}
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=30)
                    yield {"event": event["type"], "data": json.dumps(event, ensure_ascii=False)}
                except asyncio.TimeoutError:
                    yield {"event": "keepalive", "data": "{}"}
        finally:
            _sse_subscriptions.pop(thread_id, None)

    return EventSourceResponse(event_generator())


async def send_sse_event(thread_id: str, event_type: str, data: dict[str, Any]) -> None:
    """Send an SSE event to subscribers for a thread."""
    if thread_id in _sse_subscriptions:
        await _sse_subscriptions[thread_id]["queue"].put({"type": event_type, "data": data})
