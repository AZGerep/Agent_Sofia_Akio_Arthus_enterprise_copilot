"""Real-time voice and call-center intelligence for Sofia.

This module is deliberately connector-free. It consumes transcript frames, not raw
phone audio. Telephony providers such as Azure Communication Services, Akio or a
SIP gateway should be thin adapters that feed Sofia with normalized transcript
frames and receive advisor cards / voice-agent decisions.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Literal

from src.domain.business import BusinessClassification, classify_business_query, normalise_text, tokenise
from src.domain.privacy_redaction import hmac_ref, redact_text
from src.domain.knowledge_base import get_local_knowledge_base

Speaker = Literal["customer", "advisor", "sofia", "system"]


class VoiceAssistMode(str, Enum):
    """How Sofia is embedded during a phone call."""

    ADVISOR_COPILOT = "advisor_copilot"
    AUTONOMOUS_VOICE_AGENT = "autonomous_voice_agent"
    HYBRID_TRIAGE = "hybrid_triage"


class SentimentLabel(str, Enum):
    VERY_NEGATIVE = "very_negative"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"
    POSITIVE = "positive"


class UrgencyLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AdvisorCardType(str, Enum):
    EMPATHY = "empathy"
    QUESTION = "question"
    NEXT_BEST_ACTION = "next_best_action"
    KNOWLEDGE = "knowledge"
    COMPLIANCE = "compliance"
    ESCALATION = "escalation"
    SUMMARY = "summary"


@dataclass(frozen=True)
class SentimentSnapshot:
    label: SentimentLabel
    score: float
    urgency: UrgencyLevel
    frustration_markers: list[str] = field(default_factory=list)
    trend: str = "stable"

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label.value,
            "score": round(self.score, 3),
            "urgency": self.urgency.value,
            "frustration_markers": self.frustration_markers,
            "trend": self.trend,
        }


@dataclass(frozen=True)
class AdvisorCard:
    type: AdvisorCardType
    title: str
    message: str
    priority: int = 50
    suggested_phrase: str | None = None
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "type": self.type.value,
            "title": self.title,
            "message": self.message,
            "priority": self.priority,
        }
        if self.suggested_phrase:
            payload["suggested_phrase"] = self.suggested_phrase
        if self.source:
            payload["source"] = self.source
        return payload


@dataclass(frozen=True)
class VoiceAssistDecision:
    call_session_id: str
    mode: VoiceAssistMode
    speaker: Speaker
    transcript: str
    classification: BusinessClassification
    sentiment: SentimentSnapshot
    advisor_cards: list[AdvisorCard]
    can_autoreply: bool
    sofia_voice_reply: str | None
    handoff_required: bool
    compliance_flags: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_session_id": self.call_session_id,
            "mode": self.mode.value if hasattr(self.mode, "value") else self.mode,
            "speaker": self.speaker,
            "transcript": self.transcript,
            "classification": self.classification.to_dict(),
            "sentiment": self.sentiment.to_dict(),
            "advisor_cards": [card.to_dict() for card in self.advisor_cards],
            "can_autoreply": self.can_autoreply,
            "sofia_voice_reply": self.sofia_voice_reply,
            "handoff_required": self.handoff_required,
            "compliance_flags": self.compliance_flags,
        }


@dataclass
class CallSessionState:
    call_session_id: str
    mode: VoiceAssistMode
    language: str = "fr-FR"
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)
    transcript_frames: list[dict[str, Any]] = field(default_factory=list)
    sentiment_history: list[SentimentSnapshot] = field(default_factory=list)
    latest_classification: dict[str, Any] = field(default_factory=dict)
    latest_cards: list[dict[str, Any]] = field(default_factory=list)

    def append_decision(self, decision: VoiceAssistDecision, sequence: int | None = None) -> None:
        transcript_hash = hmac_ref(decision.transcript, prefix="transcript")
        redacted_preview = str(redact_text(decision.transcript, max_preview=160).value)
        preview = redacted_preview[:160] + ("…" if len(redacted_preview) > 160 else "")
        self.transcript_frames.append(
            {
                "sequence": sequence if sequence is not None else len(self.transcript_frames) + 1,
                "speaker": decision.speaker,
                "transcript_hash": transcript_hash,
                "transcript_preview": preview,
                "sentiment": decision.sentiment.to_dict(),
                "classification": decision.classification.to_dict(),
                "advisor_cards": [card.to_dict() for card in decision.advisor_cards],
                "can_autoreply": decision.can_autoreply,
                "handoff_required": decision.handoff_required,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.sentiment_history.append(decision.sentiment)
        self.latest_classification = decision.classification.to_dict()
        self.latest_cards = [card.to_dict() for card in decision.advisor_cards]

    def summary(self) -> dict[str, Any]:
        customer_frames = [frame for frame in self.transcript_frames if frame.get("speaker") == "customer"]
        last_sentiment = self.sentiment_history[-1] if self.sentiment_history else None
        if last_sentiment and hasattr(last_sentiment, 'to_dict'):
            last_sentiment = last_sentiment.to_dict()
        negative_count = sum(1 for snap in self.sentiment_history if (snap.get('label') if isinstance(snap, dict) else snap.label) in {SentimentLabel.NEGATIVE, SentimentLabel.VERY_NEGATIVE})
        return {
            "call_session_id": self.call_session_id,
            "mode": self.mode.value if hasattr(self.mode, "value") else self.mode,
            "language": self.language,
            "started_at": self.started_at,
            "frame_count": len(self.transcript_frames),
            "customer_turn_count": len(customer_frames),
            "latest_classification": self.latest_classification,
            "latest_sentiment": last_sentiment,
            "negative_turn_count": negative_count,
            "latest_advisor_cards": self.latest_cards,
        }


NEGATIVE_TERMS = {
    "colere", "enerve", "marre", "inadmissible", "honteux", "nul", "catastrophe", "scandale",
    "insupportable", "decu", "deçue", "decu", "mecontent", "mécontent", "mecontente", "reclamation",
    "plainte", "avocat", "tribunal", "refus", "bloque", "bloquee", "bloqué", "probleme", "erreur",
    "jamais", "toujours", "attends", "attente", "incompetent", "incompétent", "ridicule",
}

POSITIVE_TERMS = {
    "merci", "parfait", "super", "bien", "excellent", "rassure", "rassuré", "clair", "compris",
    "daccord", "d'accord", "ok", "gentil", "utile", "efficace",
}

URGENCY_TERMS = {
    "urgent", "urgence", "aujourd'hui", "maintenant", "immediat", "immédiat", "bloque", "hospitalisation",
    "deces", "décès", "invalidite", "invalidité", "licenciement", "preavis", "préavis",
}

CRITICAL_TERMS = {
    "suicide", "danger", "menace", "violence", "mort", "harcelement", "harcèlement", "fraude", "usurpation",
}

FRUSTRATION_PATTERNS: list[tuple[str, str]] = [
    (r"\b(3|trois|plusieurs)\s+(fois|appels?|semaines?|mois)\b", "repeat_contact"),
    (r"\bpersonne\s+ne\s+(me\s+)?rappelle\b", "no_callback"),
    (r"\bje\s+ne\s+comprends\s+pas\b", "confusion"),
    (r"\bce\s+n'?est\s+pas\s+normal\b", "perceived_unfairness"),
    (r"!{2,}", "raised_voice_or_written_intensity"),
]

IDENTITY_TERMS = {"nom", "prenom", "prénom", "date", "naissance", "numero", "numéro", "adherent", "adhérent", "contrat"}


class VoiceAssistEngine:
    """Pure business engine for phone-call assistant logic."""

    def start_session(
        self,
        *,
        mode: VoiceAssistMode = VoiceAssistMode.ADVISOR_COPILOT,
        language: str = "fr-FR",
        metadata: dict[str, Any] | None = None,
    ) -> CallSessionState:
        return CallSessionState(call_session_id=str(uuid.uuid4()), mode=mode, language=language, metadata=metadata or {})

    def analyze_turn(
        self,
        *,
        call_session_id: str,
        transcript: str,
        speaker: Speaker = "customer",
        mode: VoiceAssistMode = VoiceAssistMode.ADVISOR_COPILOT,
        metadata: dict[str, Any] | None = None,
        sentiment_history: Iterable[SentimentSnapshot] | None = None,
    ) -> VoiceAssistDecision:
        clean_transcript = " ".join((transcript or "").split())
        classification = classify_business_query(clean_transcript, metadata or {})
        sentiment = analyze_sentiment(clean_transcript, list(sentiment_history or []))
        cards = build_advisor_cards(clean_transcript, classification, sentiment, speaker=speaker, mode=mode)
        compliance_flags = compliance_flags_for(classification, sentiment, mode)
        can_autoreply = self._can_autoreply(classification, sentiment, mode, compliance_flags)
        voice_reply = build_voice_reply(clean_transcript, classification, sentiment) if can_autoreply else None
        handoff_required = classification.escalation.required or sentiment.urgency in {UrgencyLevel.HIGH, UrgencyLevel.CRITICAL}
        return VoiceAssistDecision(
            call_session_id=call_session_id,
            mode=mode,
            speaker=speaker,
            transcript=clean_transcript,
            classification=classification,
            sentiment=sentiment,
            advisor_cards=cards,
            can_autoreply=can_autoreply,
            sofia_voice_reply=voice_reply,
            handoff_required=handoff_required,
            compliance_flags=compliance_flags,
        )

    @staticmethod
    def _can_autoreply(
        classification: BusinessClassification,
        sentiment: SentimentSnapshot,
        mode: VoiceAssistMode,
        compliance_flags: list[str],
    ) -> bool:
        if mode == VoiceAssistMode.ADVISOR_COPILOT:
            return False
        if mode == VoiceAssistMode.HYBRID_TRIAGE and classification.escalation.required:
            return False
        if sentiment.urgency in {UrgencyLevel.HIGH, UrgencyLevel.CRITICAL}:
            return False
        if compliance_flags:
            return False
        return classification.confidence >= 0.55


def analyze_sentiment(text: str, history: list[SentimentSnapshot] | None = None) -> SentimentSnapshot:
    """Deterministic real-time sentiment heuristic.

    This intentionally avoids pretending to be a clinical or legally binding
    emotion detector. It is a call-center signal used to prioritize advisor help.
    """
    history = history or []
    normalized = normalise_text(text)
    tokens = tokenise(text)
    negative_hits = tokens & {normalise_text(term) for term in NEGATIVE_TERMS}
    positive_hits = tokens & {normalise_text(term) for term in POSITIVE_TERMS}
    urgency_hits = tokens & {normalise_text(term) for term in URGENCY_TERMS}
    critical_hits = tokens & {normalise_text(term) for term in CRITICAL_TERMS}

    frustration_markers = sorted({label for pattern, label in FRUSTRATION_PATTERNS if re.search(pattern, normalized, re.I)})
    caps_intensity = 1 if len(text) >= 12 and sum(1 for c in text if c.isupper()) / max(sum(1 for c in text if c.isalpha()), 1) > 0.45 else 0
    raw_score = (len(positive_hits) * 0.22) - (len(negative_hits) * 0.28) - (len(frustration_markers) * 0.18) - (caps_intensity * 0.15)
    raw_score = max(-1.0, min(1.0, raw_score))

    if raw_score <= -0.65:
        label = SentimentLabel.VERY_NEGATIVE
    elif raw_score <= -0.2:
        label = SentimentLabel.NEGATIVE
    elif raw_score >= 0.25:
        label = SentimentLabel.POSITIVE
    else:
        label = SentimentLabel.NEUTRAL

    if critical_hits:
        urgency = UrgencyLevel.CRITICAL
    elif urgency_hits or label == SentimentLabel.VERY_NEGATIVE or len(frustration_markers) >= 2:
        urgency = UrgencyLevel.HIGH
    elif label == SentimentLabel.NEGATIVE or frustration_markers:
        urgency = UrgencyLevel.MEDIUM
    else:
        urgency = UrgencyLevel.LOW

    trend = "stable"
    if history:
        delta = raw_score - history[-1].score
        if delta <= -0.25:
            trend = "worsening"
        elif delta >= 0.25:
            trend = "improving"

    return SentimentSnapshot(
        label=label,
        score=raw_score,
        urgency=urgency,
        frustration_markers=frustration_markers + sorted(critical_hits | urgency_hits),
        trend=trend,
    )


def compliance_flags_for(classification: BusinessClassification, sentiment: SentimentSnapshot, mode: VoiceAssistMode) -> list[str]:
    flags: list[str] = []
    if classification.escalation.required:
        flags.append("human_validation_required")
    if "individual_case" in classification.risk_flags:
        flags.append("individual_file_requires_system_check")
    if "regulated_financial_advice" in classification.risk_flags:
        flags.append("regulated_financial_advice_forbidden")
    if "personal_data_present" in classification.risk_flags:
        flags.append("pii_minimization_required")
    if sentiment.urgency == UrgencyLevel.CRITICAL:
        flags.append("critical_safety_or_fraud_signal")
    if mode == VoiceAssistMode.AUTONOMOUS_VOICE_AGENT and classification.confidence < 0.55:
        flags.append("low_confidence_voice_bot_must_not_guess")
    return sorted(set(flags))


def _knowledge_card(query: str, classification: BusinessClassification) -> AdvisorCard | None:
    docs = get_local_knowledge_base().search(query, route=classification.route.value, top_k=1)
    if not docs:
        return None
    doc = docs[0]
    source = str(doc.get("source") or doc.get("metadata", {}).get("source") or "knowledge_base")
    content = str(doc.get("content") or doc.get("page_content") or "")
    excerpt = content.strip().replace("\n", " ")[:240]
    return AdvisorCard(
        type=AdvisorCardType.KNOWLEDGE,
        title="Info métier à garder sous les yeux",
        message=excerpt or "Contexte documentaire trouvé, vérifier la source avant affirmation contractuelle.",
        priority=45,
        source=source,
    )


def build_advisor_cards(
    transcript: str,
    classification: BusinessClassification,
    sentiment: SentimentSnapshot,
    *,
    speaker: Speaker,
    mode: VoiceAssistMode,
) -> list[AdvisorCard]:
    if speaker != "customer":
        return []

    cards: list[AdvisorCard] = []
    if sentiment.label in {SentimentLabel.NEGATIVE, SentimentLabel.VERY_NEGATIVE}:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.EMPATHY,
                title="Désamorcer avant de répondre",
                message="Le client montre un signal de frustration. Ne commence pas par te justifier: reformule, reconnais la gêne, puis cadre la vérification.",
                priority=95,
                suggested_phrase="Je comprends que la situation soit pénible. Je vais reprendre les éléments avec vous point par point et vérifier ce que je peux confirmer.",
            )
        )

    if sentiment.trend == "worsening":
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.ESCALATION,
                title="Tension en hausse",
                message="Le sentiment se dégrade. Ralentir le rythme, éviter les promesses, proposer une reprise par un conseiller expert si nécessaire.",
                priority=90,
            )
        )

    if classification.escalation.required or sentiment.urgency in {UrgencyLevel.HIGH, UrgencyLevel.CRITICAL}:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.ESCALATION,
                title="Escalade recommandée",
                message=f"Motif: {classification.escalation.reason or sentiment.urgency.value}. File cible: {classification.escalation.queue}.",
                priority=100,
                suggested_phrase="Pour éviter de vous donner une information incomplète, je vais faire reprendre ce point par le bon service.",
            )
        )

    cards.append(
        AdvisorCard(
            type=AdvisorCardType.COMPLIANCE,
            title="Garde-fou métier",
            message="Ne confirme pas de montant, de droit ou de statut individuel sans vérification dans le système de gestion ou le contrat applicable.",
            priority=80,
        )
    )

    tokens = tokenise(transcript)
    if not (tokens & {normalise_text(term) for term in IDENTITY_TERMS}) and classification.escalation.required:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.QUESTION,
                title="Question utile suivante",
                message="Demander l'identifiant dossier/adhérent après rappel de la minimisation des données.",
                priority=70,
                suggested_phrase="Pour retrouver le bon contrat, pouvez-vous me confirmer uniquement votre référence adhérent ou dossier ?",
            )
        )

    if classification.intent in {"coverage_explanation", "document_search", "network_orientation"}:
        knowledge = _knowledge_card(transcript, classification)
        if knowledge:
            cards.append(knowledge)

    if classification.intent == "network_orientation":
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.NEXT_BEST_ACTION,
                title="Action conseiller",
                message="Orienter vers le réseau partenaire seulement après vérification du contrat et de la zone géographique.",
                priority=60,
            )
        )
    elif classification.intent in {"claim_status", "beneficiary_update"}:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.NEXT_BEST_ACTION,
                title="Action conseiller",
                message="Ouvrir le dossier de gestion, vérifier l'identité, puis résumer au client ce qui est visible et ce qui doit être confirmé.",
                priority=65,
            )
        )
    elif classification.intent in {"retirement_projection", "arbitrage_simulation"}:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.COMPLIANCE,
                title="Simulation non contractuelle",
                message="Présenter toute projection retraite/prévoyance comme indicative. Aucun conseil d'investissement personnalisé sans conseiller habilité.",
                priority=85,
            )
        )

    if mode != VoiceAssistMode.ADVISOR_COPILOT:
        cards.append(
            AdvisorCard(
                type=AdvisorCardType.COMPLIANCE,
                title="Mode vocal autonome limité",
                message="Sofia peut répondre seule aux FAQ sûres. Tout cas individuel, litigieux ou financier doit être transféré à un humain.",
                priority=75,
            )
        )

    # Keep the highest-priority unique cards for UI readability.
    unique: dict[tuple[str, str], AdvisorCard] = {}
    for card in cards:
        unique[(card.type.value, card.title)] = card
    return sorted(unique.values(), key=lambda card: card.priority, reverse=True)[:6]


def build_voice_reply(transcript: str, classification: BusinessClassification, sentiment: SentimentSnapshot) -> str:
    """Short TTS-ready answer for safe autonomous voice scenarios."""
    prefix = "Je comprends. " if sentiment.label in {SentimentLabel.NEGATIVE, SentimentLabel.VERY_NEGATIVE} else "Bien sûr. "
    if classification.intent == "coverage_explanation":
        return prefix + "Je peux vous expliquer le principe général de la garantie, mais le montant exact dépend de votre contrat. Je vais vérifier le contexte disponible puis vous orienter si nécessaire."
    if classification.intent == "network_orientation":
        return prefix + "Je peux vous aider à identifier le type de réseau ou de professionnel à vérifier. La confirmation finale dépend de votre contrat et de votre localisation."
    if classification.intent in {"retirement_projection", "arbitrage_simulation"}:
        return prefix + "Je peux donner une explication générale, mais toute simulation chiffrée ou arbitrage doit être validé par un conseiller habilité."
    return prefix + "Je vais vous répondre sur les éléments généraux disponibles. Pour un dossier personnel, je vous transférerai à un conseiller."


__all__ = [
    "AdvisorCard",
    "AdvisorCardType",
    "CallSessionState",
    "SentimentLabel",
    "SentimentSnapshot",
    "UrgencyLevel",
    "VoiceAssistDecision",
    "VoiceAssistEngine",
    "VoiceAssistMode",
    "analyze_sentiment",
    "build_advisor_cards",
    "build_voice_reply",
    "compliance_flags_for",
]
