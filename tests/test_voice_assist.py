from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.voice_assist import router as voice_assist_router
from src.domain.voice_intelligence import VoiceAssistEngine, VoiceAssistMode, analyze_sentiment


def test_sentiment_detects_frustration_and_urgency():
    snapshot = analyze_sentiment("C'est inadmissible, j'appelle pour la troisième fois et personne ne me rappelle !!!")

    assert snapshot.label.value in {"negative", "very_negative"}
    assert snapshot.urgency.value in {"medium", "high"}
    assert "repeat_contact" in snapshot.frustration_markers or "raised_voice_or_written_intensity" in snapshot.frustration_markers


def test_voice_copilot_generates_advisor_cards_and_no_autoreply():
    engine = VoiceAssistEngine()
    session = engine.start_session(mode=VoiceAssistMode.ADVISOR_COPILOT)

    decision = engine.analyze_turn(
        call_session_id=session.call_session_id,
        transcript="Je suis très mécontent, mon remboursement optique est refusé et je veux parler à un responsable.",
        mode=session.mode,
        sentiment_history=session.sentiment_history,
    )

    assert decision.classification.route.value == "health"
    assert decision.handoff_required is True
    assert decision.can_autoreply is False
    assert any(card.type.value == "empathy" for card in decision.advisor_cards)
    assert any(card.type.value == "escalation" for card in decision.advisor_cards)
    assert "human_validation_required" in decision.compliance_flags


def test_hybrid_voice_can_autoreply_only_for_low_risk_general_question():
    engine = VoiceAssistEngine()
    session = engine.start_session(mode=VoiceAssistMode.HYBRID_TRIAGE)

    decision = engine.analyze_turn(
        call_session_id=session.call_session_id,
        transcript="Bonjour, pouvez-vous expliquer comment fonctionne la télétransmission santé ?",
        mode=session.mode,
        sentiment_history=session.sentiment_history,
    )

    assert decision.can_autoreply is True
    assert decision.sofia_voice_reply is not None
    assert decision.handoff_required is False


def test_voice_assist_http_session_flow():
    mini_app = FastAPI()
    mini_app.include_router(voice_assist_router, prefix="/api")
    client = TestClient(mini_app)
    start = client.post("/api/voice-assist/sessions", json={"mode": "advisor_copilot", "metadata": {"ivr": "1"}})
    assert start.status_code == 200
    call_session_id = start.json()["call_session_id"]

    frame = client.post(
        "/api/voice-assist/analyze-frame",
        json={
            "call_session_id": call_session_id,
            "sequence": 1,
            "speaker": "customer",
            "transcript": "Je suis énervé, ça fait trois fois que j'appelle pour mon dossier remboursement abc12345.",
        },
    )
    assert frame.status_code == 200
    payload = frame.json()
    assert payload["classification"]["route"] == "health"
    assert payload["sentiment"]["urgency"] in {"medium", "high"}
    assert payload["handoff_required"] is True
    assert any(card["type"] == "empathy" for card in payload["advisor_cards"])

    summary = client.get(f"/api/voice-assist/sessions/{call_session_id}")
    assert summary.status_code == 200
    assert summary.json()["frame_count"] == 1
