"""Multimodal input support: voice and document upload endpoints."""
from __future__ import annotations

import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from src.agents.cognitive_hub import ZenithSupervisor as GerepCognitiveHub
from src.utils.config import get_settings
from src.utils.security import require_auth

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/multimodal", tags=["Multimodal"], dependencies=[Depends(require_auth)])

AUDIO_FORMATS = {"mp3", "wav", "m4a", "webm", "flac"}
DOCUMENT_FORMATS = {"pdf", "docx", "xlsx", "pptx", "png", "jpg", "jpeg"}


class VoiceRequest(BaseModel):
    user_id: str = Field(description="Unique user identifier")
    audio_data: Optional[str] = Field(None, description="Base64-encoded audio data")


class DocumentRequest(BaseModel):
    user_id: str = Field(description="Unique user identifier")
    document_text: Optional[str] = Field(None, description="Pre-extracted text")


class MultimodalRequest(BaseModel):
    user_id: str = Field(description="Unique user identifier")
    audio_data: Optional[str] = Field(None, description="Base64-encoded audio data")
    document_text: Optional[str] = Field(None, description="Extracted document text")


class MultimodalResponse(BaseModel):
    thread_id: str
    transcription: Optional[str] = None
    document_text: Optional[str] = None
    reply: str
    citations: list[str] = []
    status: str = "success"


def _validate_format(filename: str | None, allowed_formats: set[str]) -> bool:
    if not filename:
        return False
    suffix = Path(filename).suffix.lower().lstrip(".")
    return bool(suffix and suffix in allowed_formats)


def _ensure_max_size(file_data: bytes) -> None:
    max_size = get_settings().max_upload_bytes
    if len(file_data) > max_size:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="file_too_large")


async def _transcribe_audio(audio_data: bytes) -> str:
    """Transcribe audio. Fail explicitly when the required production deployment is missing."""
    if get_settings().is_production:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="voice_transcription_not_configured")
    logger.info("Dev transcription placeholder for %s bytes of audio", len(audio_data))
    return "Transcription non configurée en développement."


async def _process_document(file_data: bytes, filename: str) -> str:
    try:
        from src.utils.document_processor import GerepDocumentProcessor

        suffix = Path(filename).suffix.lower()
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(file_data)
            tmp_path = tmp.name
        try:
            processor = GerepDocumentProcessor()
            result = await processor.process_file(tmp_path)
            if not result.get("success", True):
                raise RuntimeError("document_processor_failed")
            return result.get("text") or result.get("markdown") or ""
        finally:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass
    except HTTPException:
        raise
    except Exception:
        logger.exception("Document processing failed")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="document_processing_failed")


async def _run_hub(query: str, thread_id: str) -> str:
    hub = GerepCognitiveHub()
    try:
        result = await hub.run(query, config={"configurable": {"thread_id": thread_id}})
        return result.get("analysis", "Je n'ai pas pu générer de réponse.")
    except Exception:
        logger.exception("Hub processing failed for multimodal input")
        return "Je suis désolée, le document ou l'audio a été reçu mais le traitement IA a échoué. Un conseiller doit reprendre ce cas."


@router.post("/voice", response_model=MultimodalResponse)
async def transcribe_voice(user_id: str, audio: UploadFile = File(...)):
    if not _validate_format(audio.filename, AUDIO_FORMATS):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unsupported_audio_format")
    file_data = await audio.read()
    _ensure_max_size(file_data)
    transcription = await _transcribe_audio(file_data)
    thread_id = str(uuid.uuid4())
    reply = await _run_hub(transcription, thread_id)
    return MultimodalResponse(thread_id=thread_id, transcription=transcription, reply=reply)


@router.post("/document", response_model=MultimodalResponse)
async def process_document(user_id: str, file: UploadFile = File(...)):
    if not _validate_format(file.filename, DOCUMENT_FORMATS):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unsupported_document_format")
    file_data = await file.read()
    _ensure_max_size(file_data)
    document_text = await _process_document(file_data, file.filename or "upload")
    thread_id = str(uuid.uuid4())
    reply = await _run_hub(f"Voici un document utilisateur. Analyse uniquement ce qui est utile et signale les ambiguïtés:\n{document_text[:4000]}", thread_id)
    preview = document_text[:500] + "..." if len(document_text) > 500 else document_text
    return MultimodalResponse(thread_id=thread_id, document_text=preview, reply=reply)


@router.post("/combined", response_model=MultimodalResponse)
async def process_combined(
    user_id: str,
    audio: Optional[UploadFile] = File(None),
    file: Optional[UploadFile] = File(None),
    pre_text: Optional[str] = None,
):
    transcription = None
    document_text = pre_text or ""
    if audio:
        if not _validate_format(audio.filename, AUDIO_FORMATS):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unsupported_audio_format")
        audio_data = await audio.read()
        _ensure_max_size(audio_data)
        transcription = await _transcribe_audio(audio_data)
    if file:
        if not _validate_format(file.filename, DOCUMENT_FORMATS):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unsupported_document_format")
        file_data = await file.read()
        _ensure_max_size(file_data)
        document_text = await _process_document(file_data, file.filename or "upload")

    combined_parts: list[str] = []
    if transcription:
        combined_parts.append(f"Transcription audio:\n{transcription}")
    if document_text:
        combined_parts.append(f"Document:\n{document_text[:4000]}")
    if not combined_parts:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing_multimodal_input")

    thread_id = str(uuid.uuid4())
    reply = await _run_hub("\n\n".join(combined_parts), thread_id)
    preview = document_text[:500] + "..." if len(document_text) > 500 else document_text
    return MultimodalResponse(thread_id=thread_id, transcription=transcription, document_text=preview, reply=reply)
