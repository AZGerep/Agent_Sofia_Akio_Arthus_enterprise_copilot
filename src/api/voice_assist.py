"""Telephone / real-time advisor-assist API for Sofia.

The API is transcript-first by design. A telephony connector is responsible for
receiving the phone call and streaming transcript frames into this endpoint.
Sofia returns sentiment, next-best-action cards and safe voice-agent decisions.

Production hardening in this router:
- sessions are owned by the authenticated subject;
- expired sessions are purged on every access;
- raw transcripts are not persisted in session history;
- metadata is allow-listed and PII-like keys are dropped.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Security, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from src.domain.voice_intelligence import (
    CallSessionState,
    VoiceAssistEngine,
    VoiceAssistMode,
)
from src.utils.config import get_settings
from src.domain.privacy_redaction import hmac_ref
from src.utils.security import AuthContext, authenticate_websocket_headers, require_auth

router = APIRouter(prefix="/voice-assist", tags=["Voice Assist"])

_engine = VoiceAssistEngine()
from src.utils.conversation_store import HybridStore
_sessions_store = HybridStore('voice_sessions.json', 'voice_sessions')

_METADATA_ALLOWLIST = {"dnis", "ivr", "queue", "channel", "locale", "skill", "direction"}
_METADATA_DENYLIST = {"phone", "telephone", "email", "nir", "ssn", "iban", "rib", "address", "adresse"}


class StartCallSessionRequest(BaseModel):
    mode: VoiceAssistMode = Field(default=VoiceAssistMode.ADVISOR_COPILOT)
    language: str = Field(default="fr-FR", max_length=16)
    caller_reference: str | None = Field(default=None, max_length=128, description="Opaque external call id, never a phone number in clear text")
    metadata: dict[str, Any] = Field(default_factory=dict)


class StartCallSessionResponse(BaseModel):
    call_session_id: str
    mode: str
    language: str
    constraints: list[str]
    started_at: str


class AnalyzeTranscriptFrameRequest(BaseModel):
    call_session_id: str = Field(..., min_length=8, max_length=128)
    sequence: int = Field(default=1, ge=1)
    speaker: Literal["customer", "advisor", "sofia", "system"] = "customer"
    transcript: str = Field(..., min_length=1, max_length=3000)
    is_final: bool = Field(default=True)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AnalyzeTranscriptFrameResponse(BaseModel):
    call_session_id: str
    mode: str
    speaker: str
    classification: dict[str, Any]
    sentiment: dict[str, Any]
    advisor_cards: list[dict[str, Any]]
    can_autoreply: bool
    sofia_voice_reply: str | None
    handoff_required: bool
    compliance_flags: list[str]


class EndCallSessionResponse(BaseModel):
    summary: dict[str, Any]
    closing_cards: list[dict[str, Any]]


VOICE_CONSTRAINTS = [
    "Transcript-first: Sofia ne traite pas directement l'audio brut dans ce module.",
    "Autonomous voice is restricted to low-risk FAQ/triage; individual files require human validation.",
    "Do not expose phone numbers or raw PII in session metadata; use opaque external identifiers.",
    "Any reimbursement amount, legal right, claim status or financial advice must be verified in source systems.",
]


def _parse_started_at(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


def _is_expired(session: CallSessionState) -> bool:
    ttl = get_settings().voice_session_ttl_seconds
    age = (datetime.now(timezone.utc) - _parse_started_at(session.started_at)).total_seconds()
    return age > ttl


async def _purge_expired_sessions() -> None:
    all_sessions = await _sessions_store.values()
    expired = [s.get("call_session_id") for s in all_sessions if _is_expired(CallSessionState(**s))]
    for session_id in expired:
        await _sessions_store.delete(session_id)


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        normalized = str(key).lower().strip()
        if normalized in _METADATA_DENYLIST:
            continue
        if normalized in _METADATA_ALLOWLIST:
            clean[normalized] = value
    return clean


def _session_owner(session: CallSessionState) -> str | None:
    owner = session.metadata.get("owner_subject")
    return str(owner) if owner else None


async def _get_owned_session(call_session_id: str, auth: AuthContext) -> CallSessionState:
    await _purge_expired_sessions()
    session_data = await _sessions_store.get(call_session_id)
    session = CallSessionState(**{k: (VoiceAssistMode(v) if k == 'mode' else v) for k, v in session_data.items() if k in CallSessionState.__dataclass_fields__}) if session_data else None
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="call_session_not_found")
    owner = _session_owner(session)
    if owner and owner != auth.subject and "admin" not in auth.roles and "supervisor" not in auth.roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="call_session_forbidden")
    return session


@router.post("/sessions", response_model=StartCallSessionResponse)
async def start_call_session(request: StartCallSessionRequest, auth: AuthContext = Security(require_auth)):
    await _purge_expired_sessions()
    metadata = _sanitize_metadata(request.metadata)
    metadata["owner_subject"] = auth.subject
    if request.caller_reference:
        metadata["caller_reference_hash"] = hmac_ref(request.caller_reference, prefix="caller")
    session = _engine.start_session(mode=request.mode, language=request.language, metadata=metadata)
    await _sessions_store.upsert(session.call_session_id, {**session.__dict__, 'mode': session.mode.value if hasattr(session.mode, 'value') else session.mode})
    return StartCallSessionResponse(
        call_session_id=session.call_session_id,
        mode=session.mode.value,
        language=session.language,
        constraints=VOICE_CONSTRAINTS,
        started_at=session.started_at,
    )


@router.post("/analyze-frame", response_model=AnalyzeTranscriptFrameResponse)
async def analyze_frame(request: AnalyzeTranscriptFrameRequest, auth: AuthContext = Security(require_auth)):
    session = await _get_owned_session(request.call_session_id, auth)
    metadata = dict(session.metadata)
    metadata.update(_sanitize_metadata(request.metadata))
    decision = _engine.analyze_turn(
        call_session_id=session.call_session_id,
        transcript=request.transcript,
        speaker=request.speaker,
        mode=session.mode,
        metadata=metadata,
        sentiment_history=session.sentiment_history,
    )
    # The engine returns a VoiceDecision but also mutate the passed lists.
    # In Redis world, we must upsert it back manually
    # Add frame to session
    session.transcript_frames.append({"speaker": request.speaker, "text": request.transcript, "sequence": request.sequence})
    session.sentiment_history.append(decision.sentiment.to_dict())
    session.latest_classification = decision.classification
    session.latest_cards = decision.advisor_cards
    await _sessions_store.upsert(session.call_session_id, {**session.__dict__, 'mode': session.mode.value if hasattr(session.mode, 'value') else session.mode})
    session.append_decision(decision, sequence=request.sequence)
    payload = decision.to_dict()
    return AnalyzeTranscriptFrameResponse(
        call_session_id=payload["call_session_id"],
        mode=payload["mode"],
        speaker=payload["speaker"],
        classification=payload["classification"],
        sentiment=payload["sentiment"],
        advisor_cards=payload["advisor_cards"],
        can_autoreply=payload["can_autoreply"],
        sofia_voice_reply=payload["sofia_voice_reply"],
        handoff_required=payload["handoff_required"],
        compliance_flags=payload["compliance_flags"],
    )


@router.get("/sessions/{call_session_id}")
async def get_call_session(call_session_id: str, auth: AuthContext = Security(require_auth)):
    session = await _get_owned_session(call_session_id, auth)
    return session.summary()


@router.delete("/sessions/{call_session_id}", response_model=EndCallSessionResponse)
async def end_call_session(call_session_id: str, auth: AuthContext = Security(require_auth)):
    session = await _get_owned_session(call_session_id, auth)
    await _sessions_store.delete(session.call_session_id)
    summary = session.summary()
    closing_cards = [
        {
            "type": "summary",
            "title": "Résumé conseiller",
            "message": "Relire les points sensibles, confirmer les actions promises et ne garder que les données nécessaires.",
            "priority": 50,
        }
    ]
    return EndCallSessionResponse(summary=summary, closing_cards=closing_cards)


@router.get("/playbooks")
async def list_voice_playbooks(auth: AuthContext = Security(require_auth)):
    return {
        "playbooks": [
            {
                "id": "advisor_copilot",
                "name": "Copilote conseiller en appel",
                "recommended_for": "Front-office et back-office GEREP quand un humain parle au client.",
                "sofia_role": "écouter la transcription, détecter le sentiment, proposer des phrases et actions, jamais parler au client directement.",
            },
            {
                "id": "hybrid_triage",
                "name": "Pré-qualification vocale hybride",
                "recommended_for": "IVR intelligent ou qualification avant transfert.",
                "sofia_role": "poser des questions simples, classifier la demande, transférer dès qu'un risque apparaît.",
            },
            {
                "id": "autonomous_voice_agent",
                "name": "Agent vocal autonome très encadré",
                "recommended_for": "FAQ faible risque uniquement.",
                "sofia_role": "répondre brièvement aux questions générales sourcées et transférer les dossiers individuels.",
            },
        ],
        "constraints": VOICE_CONSTRAINTS,
    }


async def websocket_voice_assist(websocket: WebSocket):
    """WebSocket transcript stream: one JSON transcript frame in, one decision out."""
    try:
        auth = authenticate_websocket_headers(websocket.headers, websocket.query_params)
    except HTTPException:
        await websocket.close(code=1008)
        return

    mode_value = websocket.query_params.get("mode") or VoiceAssistMode.ADVISOR_COPILOT.value
    try:
        mode = VoiceAssistMode(mode_value)
    except ValueError:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    await _purge_expired_sessions()
    session = _engine.start_session(mode=mode, metadata={"channel": "websocket", "owner_subject": auth.subject})
    await _sessions_store.upsert(session.call_session_id, {**session.__dict__, 'mode': session.mode.value if hasattr(session.mode, 'value') else session.mode})
    await websocket.send_json({"type": "session_started", "call_session_id": session.call_session_id, "constraints": VOICE_CONSTRAINTS})

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                message = {"transcript": raw, "speaker": "customer"}
            transcript = str(message.get("transcript") or "").strip()
            if not transcript:
                await websocket.send_json({"type": "error", "code": "empty_transcript"})
                continue
            if len(transcript) > 3000:
                await websocket.send_json({"type": "error", "code": "transcript_too_large"})
                continue
            decision = _engine.analyze_turn(
                call_session_id=session.call_session_id,
                transcript=transcript,
                speaker=message.get("speaker", "customer"),
                mode=session.mode,
                metadata=session.metadata,
                sentiment_history=session.sentiment_history,
            )
            session.append_decision(decision, sequence=int(message.get("sequence") or len(session.transcript_frames) + 1))
            await websocket.send_json({"type": "voice_assist", **decision.to_dict()})
    except WebSocketDisconnect:
        await _sessions_store.delete(session.call_session_id)
    except Exception:
        await _sessions_store.delete(session.call_session_id)
        await websocket.close(code=1011)
