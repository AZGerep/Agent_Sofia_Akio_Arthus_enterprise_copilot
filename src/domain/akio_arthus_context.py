"""Akio + Arthus integration intelligence for Sofia.

This module does *not* call Akio or Arthus directly. It defines the enterprise
contract between the omnichannel interaction layer (Akio), the system of record
(Arthus/Oracle) and Sofia's advisor-assist brain.

The core rule is intentionally strict:
- Akio tells Sofia *what is happening in the conversation*.
- Arthus tells Sofia *what is true for the insured member/contract/claim*.
- Sofia must not invent Arthus facts from an Akio transcript.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Literal

from src.domain.business import BusinessClassification, classify_business_query, normalise_text, tokenise
from src.domain.voice_intelligence import SentimentSnapshot, analyze_sentiment


class AkioChannel(str, Enum):
    VOICE = "voice"
    EMAIL = "email"
    CHAT = "chat"
    SMS = "sms"
    SOCIAL = "social"
    BACKOFFICE = "backoffice"
    UNKNOWN = "unknown"


class ArthusObjectType(str, Enum):
    MEMBER = "member"
    POLICY = "policy"
    CLAIM = "claim"
    COVERAGE = "coverage"
    CASE_HISTORY = "case_history"
    RETIREMENT_CONTRACT = "retirement_contract"
    CONTRIBUTION_SUMMARY = "contribution_summary"
    BENEFICIARY_CLAUSE = "beneficiary_clause"


class VerificationLevel(str, Enum):
    NONE = "none"
    LOW = "low"
    STANDARD = "standard"
    STRONG = "strong"


@dataclass(frozen=True)
class AkioInteraction:
    """Normalized Akio interaction payload.

    Identifiers are opaque external references. Do not put raw phone numbers,
    emails or SSNs here. Raw PII belongs in the source systems, not in Sofia logs.
    """

    interaction_id: str
    channel: AkioChannel
    transcript: str
    external_customer_ref: str | None = None
    queue: str | None = None
    agent_id: str | None = None
    language: str = "fr-FR"
    started_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "interaction_id": self.interaction_id,
            "channel": self.channel.value,
            "external_customer_ref": self.external_customer_ref,
            "queue": self.queue,
            "agent_id": self.agent_id,
            "language": self.language,
            "started_at": self.started_at,
            "transcript": self.transcript,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class ArthusLookupOperation:
    """One safe, allow-listed lookup Sofia would need from Arthus."""

    object_type: ArthusObjectType
    purpose: str
    required: bool = True
    identifiers: dict[str, str] = field(default_factory=dict)
    freshness: Literal["realtime", "near_realtime", "daily"] = "realtime"

    def to_dict(self) -> dict[str, Any]:
        return {
            "object_type": self.object_type.value,
            "purpose": self.purpose,
            "required": self.required,
            "identifiers": self.identifiers,
            "freshness": self.freshness,
        }


@dataclass(frozen=True)
class ArthusLookupPlan:
    """Minimal Arthus data Sofia needs before answering safely."""

    verification_level: VerificationLevel
    operations: list[ArthusLookupOperation]
    missing_identifiers: list[str]
    answer_blockers: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "verification_level": self.verification_level.value,
            "operations": [operation.to_dict() for operation in self.operations],
            "missing_identifiers": self.missing_identifiers,
            "answer_blockers": self.answer_blockers,
        }


@dataclass(frozen=True)
class ArthusFact:
    """A normalized fact returned by the trusted Arthus adapter.

    Public API clients must never be allowed to submit these facts directly.
    They are accepted only from a server-side trusted path so Sofia cannot turn
    caller-provided JSON into business truth.
    """

    name: str
    value: str
    source_object: ArthusObjectType
    confidence: float = 1.0
    last_verified_at: str | None = None
    provenance: Literal["trusted_arthus_adapter"] = "trusted_arthus_adapter"
    verification_signature: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "source_object": self.source_object.value,
            "confidence": round(self.confidence, 3),
            "last_verified_at": self.last_verified_at,
            "provenance": self.provenance,
            "verification_signature_present": bool(self.verification_signature),
        }


@dataclass(frozen=True)
class AdvisorTip:
    type: Literal["empathy", "akio_action", "arthus_lookup", "compliance", "next_question", "answer_guidance", "handoff"]
    title: str
    message: str
    priority: int
    suggested_phrase: str | None = None
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = {
            "type": self.type,
            "title": self.title,
            "message": self.message,
            "priority": self.priority,
        }
        if self.suggested_phrase:
            data["suggested_phrase"] = self.suggested_phrase
        if self.source:
            data["source"] = self.source
        return data


@dataclass(frozen=True)
class AkioArthusAdvisorContext:
    interaction: AkioInteraction
    classification: BusinessClassification
    sentiment: SentimentSnapshot
    arthus_lookup_plan: ArthusLookupPlan
    arthus_facts: list[ArthusFact]
    advisor_tips: list[AdvisorTip]
    akio_actions: list[dict[str, Any]]
    can_answer_now: bool
    safe_answer_strategy: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "interaction": self.interaction.to_dict(),
            "classification": self.classification.to_dict(),
            "sentiment": self.sentiment.to_dict(),
            "arthus_lookup_plan": self.arthus_lookup_plan.to_dict(),
            "arthus_facts": [fact.to_dict() for fact in self.arthus_facts],
            "advisor_tips": [tip.to_dict() for tip in self.advisor_tips],
            "akio_actions": self.akio_actions,
            "can_answer_now": self.can_answer_now,
            "safe_answer_strategy": self.safe_answer_strategy,
        }


CHANNEL_ALIASES = {
    "phone": AkioChannel.VOICE,
    "call": AkioChannel.VOICE,
    "appel": AkioChannel.VOICE,
    "voice": AkioChannel.VOICE,
    "email": AkioChannel.EMAIL,
    "mail": AkioChannel.EMAIL,
    "chat": AkioChannel.CHAT,
    "webchat": AkioChannel.CHAT,
    "sms": AkioChannel.SMS,
    "whatsapp": AkioChannel.SOCIAL,
    "facebook": AkioChannel.SOCIAL,
    "twitter": AkioChannel.SOCIAL,
    "x": AkioChannel.SOCIAL,
}

_ALLOWED_METADATA_KEYS = {
    "dnis",
    "ivr",
    "queue",
    "locale",
    "skill",
    "priority",
    "direction",
    "wrapup_code",
    "callback_requested",
}

_RAW_PII_KEYS = {"phone", "telephone", "email", "ssn", "nir", "iban", "rib", "address", "adresse"}


def _opaque(value: str, *, prefix: str = "ref") -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def _clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    metadata = metadata or {}
    clean: dict[str, Any] = {}
    for key, value in metadata.items():
        normalized_key = normalise_text(str(key)).strip()
        if normalized_key in _RAW_PII_KEYS:
            clean[f"{normalized_key}_hash"] = _opaque(str(value), prefix=normalized_key)
        elif normalized_key in _ALLOWED_METADATA_KEYS:
            clean[normalized_key] = value
    return clean


def normalize_akio_interaction(payload: dict[str, Any]) -> AkioInteraction:
    """Normalize one Akio webhook/API payload into Sofia's canonical contract."""
    metadata = _clean_metadata(payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {})
    raw_channel = normalise_text(str(payload.get("channel") or metadata.get("channel") or "unknown"))
    channel = CHANNEL_ALIASES.get(raw_channel, AkioChannel.UNKNOWN)

    transcript = str(
        payload.get("transcript")
        or payload.get("body")
        or payload.get("message")
        or payload.get("text")
        or ""
    ).strip()
    transcript = re.sub(r"\s+", " ", transcript)

    interaction_id = str(payload.get("interaction_id") or payload.get("id") or uuid.uuid4())
    raw_customer_ref = payload.get("external_customer_ref") or payload.get("customer_id") or payload.get("caller_reference")
    external_customer_ref = str(raw_customer_ref) if raw_customer_ref else None
    if external_customer_ref and any(char in external_customer_ref for char in "@+ "):
        external_customer_ref = _opaque(external_customer_ref, prefix="customer")

    return AkioInteraction(
        interaction_id=interaction_id,
        channel=channel,
        transcript=transcript,
        external_customer_ref=external_customer_ref,
        queue=str(payload.get("queue") or metadata.get("queue") or "") or None,
        agent_id=str(payload.get("agent_id") or "") or None,
        language=str(payload.get("language") or payload.get("locale") or metadata.get("locale") or "fr-FR"),
        started_at=str(payload.get("started_at") or datetime.now(timezone.utc).isoformat()),
        metadata=metadata,
    )


def build_arthus_lookup_plan(
    interaction: AkioInteraction,
    classification: BusinessClassification,
) -> ArthusLookupPlan:
    """Build an allow-listed Arthus lookup plan from business intent and risk."""
    identifiers: dict[str, str] = {}
    if interaction.external_customer_ref:
        identifiers["external_customer_ref"] = interaction.external_customer_ref
    claim_ids = classification.entities.get("claim_ids") or []
    if claim_ids:
        identifiers["claim_id"] = claim_ids[0]

    operations: list[ArthusLookupOperation] = []
    missing: list[str] = []
    blockers: list[str] = []

    personal_risk_flags = {
        "individual_case",
        "exact_benefit_requested",
        "regulated_financial_advice",
        "sensitive_or_disputed_case",
    }
    personal_or_sensitive = bool(interaction.external_customer_ref) or bool(claim_ids) or bool(set(classification.risk_flags) & personal_risk_flags)
    requires_identity = personal_or_sensitive or classification.intent in {
        "claim_status",
        "complaint",
        "beneficiary_update",
        "retirement_projection",
        "arbitrage_simulation",
    }

    if requires_identity:
        operations.append(
            ArthusLookupOperation(
                object_type=ArthusObjectType.MEMBER,
                purpose="Identifier l'adhérent sans exposer de données personnelles dans Sofia.",
                identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
            )
        )
        if not interaction.external_customer_ref:
            missing.append("external_customer_ref")
            blockers.append("identity_not_verified")

    if classification.route.value == "health":
        needs_health_contract = bool(interaction.external_customer_ref) or classification.intent == "claim_status" or "exact_benefit_requested" in classification.risk_flags
        if needs_health_contract:
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.POLICY,
                    purpose="Récupérer le contrat santé collectif actif et le niveau de garantie.",
                    identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
                )
            )
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.COVERAGE,
                    purpose="Vérifier le tableau de garanties avant toute réponse de prise en charge.",
                    identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
                )
            )
        if classification.intent == "claim_status" or claim_ids:
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.CLAIM,
                    purpose="Contrôler le statut réel du remboursement/dossier dans Arthus.",
                    identifiers={k: v for k, v in identifiers.items() if k in {"external_customer_ref", "claim_id"}},
                )
            )
            if not claim_ids and interaction.external_customer_ref:
                missing.append("claim_id")

    if classification.route.value == "retirement":
        needs_retirement_contract = bool(interaction.external_customer_ref) or classification.intent in {"retirement_projection", "arbitrage_simulation", "beneficiary_update"} or "sensitive_or_disputed_case" in classification.risk_flags
        if needs_retirement_contract:
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.RETIREMENT_CONTRACT,
                    purpose="Récupérer le contrat retraite/prévoyance actif et ses règles.",
                    identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
                )
            )
        if classification.intent in {"retirement_projection", "arbitrage_simulation"}:
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.CONTRIBUTION_SUMMARY,
                    purpose="Préparer une simulation indicative sans conseil financier personnalisé.",
                    identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
                )
            )
        if classification.intent == "beneficiary_update":
            operations.append(
                ArthusLookupOperation(
                    object_type=ArthusObjectType.BENEFICIARY_CLAUSE,
                    purpose="Vérifier la clause bénéficiaire existante avant explication de procédure.",
                    identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
                )
            )

    if classification.intent == "complaint" or "sensitive_or_disputed_case" in classification.risk_flags:
        operations.append(
            ArthusLookupOperation(
                object_type=ArthusObjectType.CASE_HISTORY,
                purpose="Lire l'historique dossier avant de répondre à une réclamation ou un litige.",
                identifiers={k: v for k, v in identifiers.items() if k == "external_customer_ref"},
            )
        )

    if "exact_benefit_requested" in classification.risk_flags:
        blockers.append("exact_amount_requires_arthus_coverage")
    if "individual_case" in classification.risk_flags:
        blockers.append("individual_case_requires_arthus_status")
    if "regulated_financial_advice" in classification.risk_flags:
        blockers.append("regulated_financial_advice_requires_authorized_advisor")

    if "regulated_financial_advice" in classification.risk_flags or "sensitive_or_disputed_case" in classification.risk_flags:
        verification = VerificationLevel.STRONG
    elif classification.route.value in {"health", "retirement"} or classification.risk_flags:
        verification = VerificationLevel.STANDARD
    elif interaction.external_customer_ref:
        verification = VerificationLevel.LOW
    else:
        verification = VerificationLevel.NONE

    # Deduplicate operations while preserving order.
    seen: set[tuple[str, str]] = set()
    unique_ops: list[ArthusLookupOperation] = []
    for operation in operations:
        key = (operation.object_type.value, operation.purpose)
        if key not in seen:
            seen.add(key)
            unique_ops.append(operation)

    return ArthusLookupPlan(
        verification_level=verification,
        operations=unique_ops,
        missing_identifiers=sorted(set(missing)),
        answer_blockers=sorted(set(blockers)),
    )


def normalize_arthus_facts(raw_facts: Iterable[dict[str, Any]] | None, *, trusted_source: bool = False) -> list[ArthusFact]:
    """Normalize server-side Arthus facts.

    `trusted_source=False` intentionally discards all facts. This prevents API
    clients from forging claim status, coverage or reimbursement information.
    Only the future Arthus adapter should call this with `trusted_source=True`.
    """
    if raw_facts and not trusted_source:
        return []

    facts: list[ArthusFact] = []
    for raw in raw_facts or []:
        try:
            object_type = ArthusObjectType(str(raw.get("source_object") or raw.get("object_type") or "member"))
        except ValueError:
            object_type = ArthusObjectType.MEMBER
        name = str(raw.get("name") or raw.get("field") or "fact")[:80]
        value = str(raw.get("value") or "")[:500]
        if not value:
            continue
        confidence = max(0.0, min(1.0, float(raw.get("confidence") or 1.0)))
        facts.append(
            ArthusFact(
                name=name,
                value=value,
                source_object=object_type,
                confidence=confidence,
                last_verified_at=str(raw.get("last_verified_at") or "") or None,
                verification_signature=str(raw.get("verification_signature") or raw.get("signature") or "") or None,
            )
        )
    return facts


def _akio_actions(interaction: AkioInteraction, classification: BusinessClassification, sentiment: SentimentSnapshot) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = [
        {
            "action": "tag_interaction",
            "payload": {
                "interaction_id": interaction.interaction_id,
                "tags": [classification.route.value, classification.intent, sentiment.label.value],
            },
            "why": "Rendre la demande retrouvable dans Akio pour supervision et reporting.",
        },
        {
            "action": "attach_sofia_summary",
            "payload": {
                "interaction_id": interaction.interaction_id,
                "summary_fields": ["intent", "risk_flags", "missing_arthus_data", "advisor_tips"],
            },
            "why": "Éviter que le conseiller ressaisisse le contexte en note d'appel.",
        },
    ]
    if sentiment.urgency.value in {"high", "critical"} or classification.escalation.required:
        actions.append(
            {
                "action": "raise_priority_or_transfer",
                "payload": {
                    "interaction_id": interaction.interaction_id,
                    "target_queue": classification.escalation.queue or "expert_backoffice",
                },
                "why": "Le signal émotionnel ou métier nécessite une reprise humaine prioritaire.",
            }
        )
    if interaction.channel == AkioChannel.VOICE and sentiment.frustration_markers:
        actions.append(
            {
                "action": "mark_call_for_quality_review",
                "payload": {"interaction_id": interaction.interaction_id, "markers": sentiment.frustration_markers},
                "why": "Conversation vocale à relire pour amélioration qualité et coaching conseiller.",
            }
        )
    return actions


def _tips(
    interaction: AkioInteraction,
    classification: BusinessClassification,
    sentiment: SentimentSnapshot,
    plan: ArthusLookupPlan,
    facts: list[ArthusFact],
) -> list[AdvisorTip]:
    tips: list[AdvisorTip] = []

    if sentiment.label.value in {"negative", "very_negative"}:
        tips.append(
            AdvisorTip(
                type="empathy",
                title="Calmer avant de traiter",
                message="Le client montre un signal de frustration. Reconnais le problème avant de demander des pièces ou de vérifier le dossier.",
                priority=5,
                suggested_phrase="Je comprends votre agacement. Je vais reprendre les éléments avec vous et vérifier ce qui est réellement visible dans votre dossier.",
                source="Akio transcript + sentiment",
            )
        )

    if plan.verification_level in {VerificationLevel.STANDARD, VerificationLevel.STRONG}:
        tips.append(
            AdvisorTip(
                type="compliance",
                title="Vérification d'identité obligatoire",
                message=f"Niveau requis: {plan.verification_level.value}. Ne pas donner de statut dossier ou montant sans vérification.",
                priority=10,
                suggested_phrase="Avant de consulter votre dossier, je dois vérifier quelques éléments d'identification.",
                source="Arthus access policy",
            )
        )

    for missing in plan.missing_identifiers:
        if missing == "external_customer_ref":
            tips.append(
                AdvisorTip(
                    type="next_question",
                    title="Référence client manquante",
                    message="Akio ne fournit pas de référence client opaque. Le conseiller doit rattacher l'interaction au bon adhérent/entreprise avant toute réponse personnalisée.",
                    priority=12,
                    suggested_phrase="Pouvez-vous me confirmer votre référence adhérent ou les éléments nécessaires pour retrouver votre contrat ?",
                    source="Akio payload",
                )
            )
        elif missing == "claim_id":
            tips.append(
                AdvisorTip(
                    type="next_question",
                    title="Numéro de dossier manquant",
                    message="Pour un statut de remboursement, Sofia doit récupérer le dossier exact dans Arthus.",
                    priority=15,
                    suggested_phrase="Avez-vous le numéro de dossier ou la date de l'acte concerné ?",
                    source="Arthus lookup plan",
                )
            )

    for operation in plan.operations[:5]:
        tips.append(
            AdvisorTip(
                type="arthus_lookup",
                title=f"Consulter Arthus: {operation.object_type.value}",
                message=operation.purpose,
                priority=25,
                source="Arthus lookup plan",
            )
        )

    if not facts and plan.answer_blockers:
        tips.append(
            AdvisorTip(
                type="answer_guidance",
                title="Ne pas inventer la réponse",
                message="Sofia n'a pas encore les faits Arthus. Répondre uniquement en procédure générale et annoncer une vérification.",
                priority=8,
                suggested_phrase="Je ne veux pas vous donner une information approximative. Je vais vérifier le contrat/le dossier avant de confirmer.",
                source="Sofia safety policy",
            )
        )
    elif facts:
        tips.append(
            AdvisorTip(
                type="answer_guidance",
                title="Faits Arthus disponibles",
                message="Utiliser uniquement les faits vérifiés listés, sans extrapoler au-delà du contrat ou du dossier consulté.",
                priority=20,
                source="Arthus normalized facts",
            )
        )

    if classification.escalation.required or sentiment.urgency.value in {"high", "critical"}:
        tips.append(
            AdvisorTip(
                type="handoff",
                title="Escalade recommandée",
                message=f"Motif: {classification.escalation.reason or 'sentiment/urgence'}. File cible: {classification.escalation.queue or 'expert_backoffice'}.",
                priority=3,
                source="Sofia escalation policy",
            )
        )

    return sorted(tips, key=lambda tip: tip.priority)


def build_akio_arthus_advisor_context(payload: dict[str, Any], *, trust_arthus_facts: bool = False) -> AkioArthusAdvisorContext:
    """Build the advisor context Sofia should display inside/next to Akio."""
    interaction = normalize_akio_interaction(payload.get("akio_interaction", payload))
    classification = classify_business_query(interaction.transcript, {**interaction.metadata, "channel": interaction.channel.value})
    sentiment = analyze_sentiment(interaction.transcript)
    plan = build_arthus_lookup_plan(interaction, classification)
    raw_facts = payload.get("trusted_arthus_facts") if "trusted_arthus_facts" in payload else payload.get("arthus_facts")
    facts = normalize_arthus_facts(raw_facts, trusted_source=trust_arthus_facts)

    has_required_facts = bool(facts) or not plan.answer_blockers
    can_answer_now = has_required_facts and not classification.escalation.required and sentiment.urgency.value not in {"high", "critical"}
    if can_answer_now:
        strategy = "answer_with_verified_facts_or_general_policy"
    elif plan.answer_blockers:
        strategy = "ask_identity_or_query_arthus_before_personalized_answer"
    elif classification.escalation.required:
        strategy = "human_handoff_with_sofia_summary"
    else:
        strategy = "deescalate_and_collect_missing_context"

    return AkioArthusAdvisorContext(
        interaction=interaction,
        classification=classification,
        sentiment=sentiment,
        arthus_lookup_plan=plan,
        arthus_facts=facts,
        advisor_tips=_tips(interaction, classification, sentiment, plan, facts),
        akio_actions=_akio_actions(interaction, classification, sentiment),
        can_answer_now=can_answer_now,
        safe_answer_strategy=strategy,
    )


AKIO_ARTHUS_PLAYBOOKS: list[dict[str, Any]] = [
    {
        "id": "voice_claim_status",
        "name": "Appel remboursement santé",
        "akio_role": "Fournir interaction_id, canal, transcript, queue, référence client opaque et signaux temps réel.",
        "arthus_role": "Confirmer identité, contrat actif, tableau de garanties et statut dossier avant toute réponse.",
        "sofia_rule": "Sofia conseille le téléconseiller; elle ne confirme jamais un montant/statut sans fait Arthus.",
    },
    {
        "id": "email_coverage_question",
        "name": "Email garantie optique/dentaire",
        "akio_role": "Créer le ticket, transmettre sujet/corps, rattacher au client si disponible.",
        "arthus_role": "Retourner contrat actif et garanties applicables.",
        "sofia_rule": "Réponse brouillon avec sources, validation humaine si cas individuel ou montant exact.",
    },
    {
        "id": "retirement_or_providence",
        "name": "Question retraite/prévoyance",
        "akio_role": "Qualifier le canal et l'urgence, pousser vers file habilitée si nécessaire.",
        "arthus_role": "Fournir contrat, cotisations, clause bénéficiaire ou éléments de prévoyance autorisés.",
        "sofia_rule": "Simulation indicative seulement, jamais conseil financier personnalisé automatisé.",
    },
    {
        "id": "complaint_dispute",
        "name": "Réclamation ou litige",
        "akio_role": "Prioriser l'interaction, historiser les contacts et pièces jointes.",
        "arthus_role": "Fournir historique de dossier et décisions précédentes.",
        "sofia_rule": "Préparer synthèse et prochaine action; escalade obligatoire.",
    },
]


__all__ = [
    "AKIO_ARTHUS_PLAYBOOKS",
    "AkioArthusAdvisorContext",
    "AkioChannel",
    "AkioInteraction",
    "AdvisorTip",
    "ArthusFact",
    "ArthusLookupOperation",
    "ArthusLookupPlan",
    "ArthusObjectType",
    "VerificationLevel",
    "build_akio_arthus_advisor_context",
    "build_arthus_lookup_plan",
    "normalize_akio_interaction",
    "normalize_arthus_facts",
]
