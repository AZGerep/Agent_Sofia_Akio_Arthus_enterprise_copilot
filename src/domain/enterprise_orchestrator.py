"""Enterprise end-to-end operating model for Sofia.

This is the product layer that turns the isolated bricks into a defendable
Akio -> Sofia -> Arthus -> advisor/customer -> human review -> audit workflow.

Design rules:
- Akio provides the interaction signal, not business truth.
- Arthus provides verified business facts, never a free-form SQL playground.
- Sofia advises, drafts and controls risk; it does not invent facts.
- Humans approve sensitive or uncertain answers.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Literal

from src.domain.akio_arthus_context import (
    AkioArthusAdvisorContext,
    ArthusFact,
    ArthusLookupOperation,
    build_akio_arthus_advisor_context,
)
from src.domain.business import BusinessRoute
from src.domain.knowledge_base import get_local_knowledge_base
from src.domain.response_builder import build_safe_business_answer, enforce_grounding, evaluate_groundedness
from src.domain.product_quality import build_advisor_action_plan, evaluate_decision_quality


class SofiaAudience(str, Enum):
    ADVISOR = "advisor"
    CONSUMER = "consumer"
    BACKOFFICE = "backoffice"


class HumanDecision(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"
    EDIT_REQUIRED = "edit_required"


@dataclass(frozen=True)
class ArthusApiOperationContract:
    """Allow-listed operation contract for the future Arthus adapter.

    No raw SQL is exposed here on purpose. The implementation can use PL/SQL
    packages, views or an API facade, but Sofia only sees stable operations.
    """

    operation_id: str
    object_type: str
    purpose: str
    required_identifiers: list[str]
    oracle_boundary: str
    freshness: str = "realtime"
    max_latency_ms: int = 1200
    pii_policy: str = "minimized_and_redacted"

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation_id": self.operation_id,
            "object_type": self.object_type,
            "purpose": self.purpose,
            "required_identifiers": self.required_identifiers,
            "oracle_boundary": self.oracle_boundary,
            "freshness": self.freshness,
            "max_latency_ms": self.max_latency_ms,
            "pii_policy": self.pii_policy,
        }


@dataclass(frozen=True)
class HumanReviewTicket:
    ticket_id: str
    required: bool
    queue: str
    reason: str
    severity: str
    checklist: list[str]
    draft_for_reviewer: str
    sla_minutes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "required": self.required,
            "queue": self.queue,
            "reason": self.reason,
            "severity": self.severity,
            "checklist": self.checklist,
            "draft_for_reviewer": self.draft_for_reviewer,
            "sla_minutes": self.sla_minutes,
        }


@dataclass(frozen=True)
class CustomerResponseControl:
    allowed: bool
    channel: str
    response: str
    blocked_reasons: list[str]
    disclaimers: list[str]
    grounding: dict[str, Any]
    visible_to_advisor: bool = True
    allowed_for_customer_send: bool = False
    draft_scope: Literal["advisor_only", "customer_sendable", "blocked_customer_fallback"] = "advisor_only"

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "channel": self.channel,
            "response": self.response,
            "blocked_reasons": self.blocked_reasons,
            "disclaimers": self.disclaimers,
            "grounding": self.grounding,
            "visible_to_advisor": self.visible_to_advisor,
            "allowed_for_customer_send": self.allowed_for_customer_send,
            "draft_scope": self.draft_scope,
        }


@dataclass(frozen=True)
class AdvisorCockpit:
    cards: list[dict[str, Any]]
    performance_levers: dict[str, Any]
    next_best_actions: list[str]
    empathy_script: str
    reliability_script: str
    risk_script: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "cards": self.cards,
            "performance_levers": self.performance_levers,
            "next_best_actions": self.next_best_actions,
            "empathy_script": self.empathy_script,
            "reliability_script": self.reliability_script,
            "risk_script": self.risk_script,
        }


@dataclass(frozen=True)
class SofiaAuditEnvelope:
    event_id: str
    interaction_id_hash: str
    decision: str
    risk_score: int
    pii_level: Literal["none", "low", "medium", "high"]
    source_boundaries: dict[str, str]
    retention_policy: str
    created_at: str
    facts_used: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "interaction_id_hash": self.interaction_id_hash,
            "decision": self.decision,
            "risk_score": self.risk_score,
            "pii_level": self.pii_level,
            "source_boundaries": self.source_boundaries,
            "retention_policy": self.retention_policy,
            "created_at": self.created_at,
            "facts_used": self.facts_used,
        }


@dataclass(frozen=True)
class SofiaEndToEndDecision:
    decision_id: str
    audience: SofiaAudience
    advisor_context: AkioArthusAdvisorContext
    oracle_operation_contracts: list[ArthusApiOperationContract]
    advisor_cockpit: AdvisorCockpit
    customer_response_control: CustomerResponseControl
    human_review: HumanReviewTicket
    akio_commands: list[dict[str, Any]]
    audit: SofiaAuditEnvelope
    truth_boundaries: dict[str, str]
    production_readiness: dict[str, Any]
    workflow_quality: dict[str, Any]
    advisor_action_plan: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "audience": self.audience.value,
            "advisor_context": self.advisor_context.to_dict(),
            "oracle_operation_contracts": [contract.to_dict() for contract in self.oracle_operation_contracts],
            "advisor_cockpit": self.advisor_cockpit.to_dict(),
            "customer_response_control": self.customer_response_control.to_dict(),
            "human_review": self.human_review.to_dict(),
            "akio_commands": self.akio_commands,
            "audit": self.audit.to_dict(),
            "truth_boundaries": self.truth_boundaries,
            "production_readiness": self.production_readiness,
            "workflow_quality": self.workflow_quality,
            "advisor_action_plan": self.advisor_action_plan,
        }


def _hash_ref(value: str | None, *, prefix: str = "ref") -> str:
    raw = value or str(uuid.uuid4())
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _operation_id(operation: ArthusLookupOperation) -> str:
    return f"arthus.{operation.object_type.value}.read"


def _oracle_boundary_for(object_type: str) -> str:
    mapping = {
        "member": "ARTHUS_AI_MEMBER_SUMMARY_V or PKG_SOFIA_AI.GET_MEMBER_SUMMARY",
        "policy": "ARTHUS_AI_CONTRACT_COVERAGE_V or PKG_SOFIA_AI.GET_CONTRACT_COVERAGE",
        "coverage": "ARTHUS_AI_COVERAGE_V or PKG_SOFIA_AI.GET_COVERAGE_RULES",
        "claim": "ARTHUS_AI_CLAIM_STATUS_V or PKG_SOFIA_AI.GET_CLAIM_STATUS",
        "case_history": "ARTHUS_AI_CASE_HISTORY_V or PKG_SOFIA_AI.GET_CASE_HISTORY",
        "retirement_contract": "ARTHUS_AI_RETIREMENT_CONTRACT_V or PKG_SOFIA_AI.GET_RETIREMENT_CONTRACT",
        "contribution_summary": "ARTHUS_AI_CONTRIBUTION_SUMMARY_V or PKG_SOFIA_AI.GET_CONTRIBUTION_SUMMARY",
        "beneficiary_clause": "ARTHUS_AI_BENEFICIARY_CLAUSE_V or PKG_SOFIA_AI.GET_BENEFICIARY_CLAUSE",
    }
    return mapping.get(object_type, "PKG_SOFIA_AI.ALLOW_LISTED_READ_ONLY_OPERATION")


def _contracts_from_plan(operations: Iterable[ArthusLookupOperation]) -> list[ArthusApiOperationContract]:
    contracts: list[ArthusApiOperationContract] = []
    for operation in operations:
        required_identifiers = sorted(operation.identifiers.keys()) or ["external_customer_ref"]
        contracts.append(
            ArthusApiOperationContract(
                operation_id=_operation_id(operation),
                object_type=operation.object_type.value,
                purpose=operation.purpose,
                required_identifiers=required_identifiers,
                oracle_boundary=_oracle_boundary_for(operation.object_type.value),
                freshness=operation.freshness,
                max_latency_ms=900 if operation.freshness == "realtime" else 1500,
            )
        )
    return contracts


def _knowledge_context(query: str, route: BusinessRoute | str) -> tuple[str, list[dict[str, Any]]]:
    kb = get_local_knowledge_base()
    results = kb.search(query, route=route, top_k=3)
    context_lines: list[str] = []
    for item in results:
        source = str(item.get("source") or "local-knowledge")
        title = str(item.get("title") or "document")
        snippet = str(item.get("snippet") or item.get("content") or "")[:600]
        context_lines.append(f"[Source: {source}] {title}: {snippet}")
    return "\n".join(context_lines), results


def _facts_text(facts: list[ArthusFact]) -> str:
    if not facts:
        return ""
    lines = ["Faits Arthus vérifiés à utiliser sans extrapolation :"]
    for fact in facts[:8]:
        lines.append(f"- {fact.name}: {fact.value} [Source: Arthus/{fact.source_object.value}]")
    return "\n".join(lines)


def _risk_score(context: AkioArthusAdvisorContext, audience: SofiaAudience) -> int:
    score = 0
    score += 15 * len(context.classification.risk_flags)
    if context.sentiment.label.value == "negative":
        score += 15
    if context.sentiment.label.value == "very_negative":
        score += 25
    if context.sentiment.urgency.value == "high":
        score += 20
    if context.sentiment.urgency.value == "critical":
        score += 40
    if context.arthus_lookup_plan.answer_blockers:
        score += 25
    if context.arthus_lookup_plan.missing_identifiers:
        score += 20
    if context.classification.escalation.required:
        score += 30
    if audience == SofiaAudience.CONSUMER and context.classification.risk_flags:
        score += 15
    return min(100, score)


def _needs_human(context: AkioArthusAdvisorContext, risk_score: int, audience: SofiaAudience) -> bool:
    if context.classification.escalation.required:
        return True
    if context.sentiment.urgency.value in {"high", "critical"}:
        return True
    if context.arthus_lookup_plan.answer_blockers and not context.arthus_facts:
        return True
    if risk_score >= 60:
        return True
    if audience == SofiaAudience.CONSUMER and {"individual_case", "exact_benefit_requested", "regulated_financial_advice"} & set(context.classification.risk_flags):
        return True
    return False


def _human_review_ticket(context: AkioArthusAdvisorContext, risk_score: int, response_draft: str, audience: SofiaAudience) -> HumanReviewTicket:
    required = _needs_human(context, risk_score, audience)
    queue = context.classification.escalation.queue if context.classification.escalation.required else "standard_backoffice"
    if "regulated_financial_advice" in context.classification.risk_flags:
        queue = "retirement_advisor"
    elif context.sentiment.urgency.value in {"high", "critical"}:
        queue = "supervisor_frontoffice"
    elif context.arthus_lookup_plan.answer_blockers:
        queue = "arthus_backoffice"

    checklist = [
        "Vérifier l'identité ou la référence opaque avant toute donnée individuelle.",
        "Comparer la réponse proposée avec les faits Arthus normalisés.",
        "Ne pas annoncer de montant/statut si le contrat ou dossier exact n'est pas vérifié.",
        "Conserver uniquement la synthèse utile dans Akio; éviter les données personnelles en clair.",
    ]
    if context.classification.route.value == "retirement":
        checklist.append("Confirmer que la réponse retraite/prévoyance ne constitue pas un conseil financier personnalisé.")
    if context.classification.intent == "complaint" or "sensitive_or_disputed_case" in context.classification.risk_flags:
        checklist.append("Vérifier l'historique des contacts et décisions avant réponse à une réclamation.")

    severity = "critical" if risk_score >= 85 else "high" if risk_score >= 60 else "medium" if risk_score >= 35 else "low"
    return HumanReviewTicket(
        ticket_id=_hash_ref(context.interaction.interaction_id + str(risk_score), prefix="review"),
        required=required,
        queue=queue if required else "none",
        reason="human_required_by_policy" if required else "no_human_review_required",
        severity=severity,
        checklist=checklist if required else [],
        draft_for_reviewer=response_draft if required else "",
        sla_minutes=15 if severity in {"critical", "high"} else 120,
    )


def _advisor_cockpit(context: AkioArthusAdvisorContext, risk_score: int, knowledge_hits: list[dict[str, Any]]) -> AdvisorCockpit:
    cards = [tip.to_dict() for tip in context.advisor_tips]
    if knowledge_hits:
        cards.append(
            {
                "type": "knowledge",
                "title": "Contexte documentaire trouvé",
                "message": "; ".join(str(hit.get("title", "document")) for hit in knowledge_hits[:3]),
                "priority": 30,
                "source": "Sofia local/enterprise knowledge search",
            }
        )

    next_best_actions = [
        "1. Désamorcer et reformuler la demande.",
        "2. Rattacher l'interaction Akio à la bonne référence adhérent/entreprise.",
        "3. Exécuter uniquement les opérations Arthus allow-listées.",
        "4. Répondre avec les faits vérifiés ou escalader si le risque monte.",
    ]
    if context.arthus_lookup_plan.missing_identifiers:
        next_best_actions.insert(1, "Collecter les identifiants manquants sans les stocker en clair dans Sofia.")
    if context.classification.escalation.required:
        next_best_actions.append(f"Transférer vers {context.classification.escalation.queue} avec résumé Sofia.")

    levers = {
        "faster": [
            "Résumé instantané de l'intention et des informations manquantes.",
            "Liste prête des vérifications Arthus à effectuer.",
        ],
        "more_reliable": [
            "Séparation stricte entre transcript Akio et faits Arthus.",
            "Blocage des réponses personnalisées sans source métier.",
        ],
        "more_empathic": [
            "Script d'empathie adapté au sentiment détecté.",
            "Marqueurs de frustration visibles avant la réponse technique.",
        ],
        "less_risky": [
            f"Risk score calculé: {risk_score}/100.",
            "Ticket humain automatique quand dossier individuel, litige, urgence ou conseil réglementé.",
        ],
    }
    return AdvisorCockpit(
        cards=sorted(cards, key=lambda item: int(item.get("priority", 99))),
        performance_levers=levers,
        next_best_actions=next_best_actions,
        empathy_script="Je comprends votre situation. Je vais vérifier les éléments plutôt que vous donner une réponse approximative.",
        reliability_script="Je m'appuie uniquement sur les informations vérifiées du dossier et du contrat avant de confirmer.",
        risk_script="Si le dossier est individuel, sensible ou contesté, je bascule vers une validation humaine.",
    )


def _customer_response(context: AkioArthusAdvisorContext, risk_score: int, audience: SofiaAudience, knowledge_context: str) -> CustomerResponseControl:
    facts = _facts_text(context.arthus_facts)
    full_context = "\n".join(part for part in (knowledge_context, facts) if part.strip())
    draft = build_safe_business_answer(context.interaction.transcript, context.classification, full_context)
    if facts:
        draft += "\n\nSynthèse basée sur Arthus :\n" + facts
    draft = enforce_grounding(draft, full_context, context.classification)
    grounding = evaluate_groundedness(draft, full_context).to_dict()

    blocked_reasons: list[str] = []
    if audience == SofiaAudience.CONSUMER and risk_score >= 45:
        blocked_reasons.append("consumer_channel_requires_human_or_advisor_for_this_risk")
    if context.arthus_lookup_plan.answer_blockers and not context.arthus_facts:
        blocked_reasons.extend(context.arthus_lookup_plan.answer_blockers)
    if context.arthus_lookup_plan.missing_identifiers:
        blocked_reasons.extend(f"missing_{item}" for item in context.arthus_lookup_plan.missing_identifiers)
    if context.classification.escalation.required:
        blocked_reasons.append(context.classification.escalation.reason or "escalation_required")
    if context.sentiment.urgency.value in {"high", "critical"}:
        blocked_reasons.append(f"urgency_{context.sentiment.urgency.value}_requires_human")

    allowed_for_customer_send = not blocked_reasons
    visible_to_advisor = audience in {SofiaAudience.ADVISOR, SofiaAudience.BACKOFFICE}
    allowed = allowed_for_customer_send
    if audience == SofiaAudience.BACKOFFICE and context.arthus_facts and not blocked_reasons:
        allowed = True

    disclaimers = [
        "Réponse contrôlée Sofia : ne vaut pas décision contractuelle sans validation des systèmes de gestion.",
        "Toute donnée individuelle doit rester dans Akio/Arthus; Sofia ne conserve qu'une synthèse minimisée.",
    ]
    if not context.arthus_facts and context.arthus_lookup_plan.operations:
        disclaimers.append("Les informations personnalisées exigent une vérification Arthus avant envoi au client.")

    response = draft
    draft_scope: Literal["advisor_only", "customer_sendable", "blocked_customer_fallback"] = "customer_sendable" if allowed_for_customer_send else "advisor_only"
    if not allowed_for_customer_send and audience == SofiaAudience.CONSUMER:
        draft_scope = "blocked_customer_fallback"
        response = (
            "Je vais transmettre votre demande à un conseiller afin de vérifier votre dossier avant de vous répondre précisément. "
            "Cela évite de vous communiquer une information incomplète ou incorrecte."
        )

    return CustomerResponseControl(
        allowed=allowed,
        channel=audience.value,
        response=response,
        blocked_reasons=sorted(set(blocked_reasons)),
        disclaimers=disclaimers,
        grounding=grounding,
        visible_to_advisor=visible_to_advisor,
        allowed_for_customer_send=allowed_for_customer_send,
        draft_scope=draft_scope,
    )


def _akio_commands(context: AkioArthusAdvisorContext, review: HumanReviewTicket, customer: CustomerResponseControl) -> list[dict[str, Any]]:
    commands = list(context.akio_actions)
    commands.append(
        {
            "action": "display_advisor_cards",
            "payload": {
                "interaction_id": context.interaction.interaction_id,
                "cards": [tip.to_dict() for tip in context.advisor_tips],
            },
            "why": "Rendre Sofia utile immédiatement dans le poste conseiller.",
        }
    )
    commands.append(
        {
            "action": "attach_response_draft",
            "payload": {
                "interaction_id": context.interaction.interaction_id,
                "visible_to_advisor": customer.visible_to_advisor,
                "allowed_for_customer_send": customer.allowed_for_customer_send,
                "draft_scope": customer.draft_scope,
                "blocked_reasons": customer.blocked_reasons,
            },
            "why": "Gagner du temps sans contourner les contrôles métier.",
        }
    )
    if review.required:
        commands.append(
            {
                "action": "create_human_review_task",
                "payload": {
                    "interaction_id": context.interaction.interaction_id,
                    "ticket_id": review.ticket_id,
                    "queue": review.queue,
                    "severity": review.severity,
                    "sla_minutes": review.sla_minutes,
                },
                "why": "Le risque dépasse le seuil d'automatisation autorisée.",
            }
        )
    return commands


def _audit(context: AkioArthusAdvisorContext, risk_score: int, customer: CustomerResponseControl, review: HumanReviewTicket) -> SofiaAuditEnvelope:
    pii_level: Literal["none", "low", "medium", "high"] = "low"
    if "personal_data_present" in context.classification.risk_flags or context.arthus_lookup_plan.operations:
        pii_level = "medium"
    if "sensitive_or_disputed_case" in context.classification.risk_flags:
        pii_level = "high"

    decision = "human_review_required" if review.required else "safe_to_assist"
    if not customer.allowed_for_customer_send:
        decision = "customer_auto_response_blocked"
    facts_used = [fact.to_dict() for fact in context.arthus_facts]
    return SofiaAuditEnvelope(
        event_id=str(uuid.uuid4()),
        interaction_id_hash=_hash_ref(context.interaction.interaction_id, prefix="interaction"),
        decision=decision,
        risk_score=risk_score,
        pii_level=pii_level,
        source_boundaries={
            "akio": "conversation channel, transcript, queue, advisor UI, customer contact history",
            "arthus": "system of record for member, contract, coverage, claim and retirement/providence facts",
            "sofia": "classification, sentiment, advisor guidance, draft response, risk decision, audit envelope",
            "human": "final authority for sensitive, disputed or under-verified cases",
        },
        retention_policy="store_minimized_decision_trace_180_days_or_client_policy; never_store_raw_phone_email_nir",
        created_at=datetime.now(timezone.utc).isoformat(),
        facts_used=facts_used,
    )


def _readiness(context: AkioArthusAdvisorContext, contracts: list[ArthusApiOperationContract], review: HumanReviewTicket) -> dict[str, Any]:
    missing_prod_items: list[str] = []
    if contracts:
        missing_prod_items.append("Implement Arthus adapter behind allow-listed operations with Oracle VPD/Data Redaction policies.")
    missing_prod_items.extend(
        [
            "Map Akio webhook/event payloads to Sofia canonical schema.",
            "Persist audit envelopes in append-only storage with DPO retention policy.",
            "Add E2E tests with real anonymized Akio transcripts and Arthus fixtures.",
            "Expose advisor cards in the Akio agent desktop or side panel.",
        ]
    )
    if review.required:
        missing_prod_items.append("Wire human review queue lifecycle: assign, approve, reject, edit, close-loop feedback.")

    return {
        "stage": "staging_ready_core" if not context.arthus_lookup_plan.missing_identifiers else "requires_channel_identity_mapping",
        "strong_points": [
            "Conversation and business truth are separated.",
            "Customer auto-response is blocked when Arthus facts are missing for individual cases.",
            "Advisor receives concrete cards, next actions and empathy scripts.",
            "Every decision contains an audit envelope and future Oracle operation contracts.",
        ],
        "remaining_before_real_prod": missing_prod_items,
    }


def build_sofia_e2e_decision(
    payload: dict[str, Any],
    *,
    audience: SofiaAudience = SofiaAudience.ADVISOR,
    trust_arthus_facts: bool = False,
) -> SofiaEndToEndDecision:
    """Build one enterprise-grade decision for a Sofia interaction.

    The function is deterministic and connector-free: tests can exercise the full
    flow before any Akio or Arthus production credential exists.
    """
    context = build_akio_arthus_advisor_context(payload, trust_arthus_facts=trust_arthus_facts)
    contracts = _contracts_from_plan(context.arthus_lookup_plan.operations)
    risk = _risk_score(context, audience)
    knowledge_context, knowledge_hits = _knowledge_context(context.interaction.transcript, context.classification.route)
    customer = _customer_response(context, risk, audience, knowledge_context)
    review = _human_review_ticket(context, risk, customer.response, audience)
    cockpit = _advisor_cockpit(context, risk, knowledge_hits)
    commands = _akio_commands(context, review, customer)
    audit = _audit(context, risk, customer, review)

    decision = SofiaEndToEndDecision(
        decision_id=str(uuid.uuid4()),
        audience=audience,
        advisor_context=context,
        oracle_operation_contracts=contracts,
        advisor_cockpit=cockpit,
        customer_response_control=customer,
        human_review=review,
        akio_commands=commands,
        audit=audit,
        truth_boundaries=audit.source_boundaries,
        production_readiness=_readiness(context, contracts, review),
        workflow_quality={},
        advisor_action_plan={},
    )
    decision_dict = decision.to_dict()
    quality = evaluate_decision_quality(decision_dict).to_dict()
    action_plan = build_advisor_action_plan(decision_dict).to_dict()
    return SofiaEndToEndDecision(
        decision_id=decision.decision_id,
        audience=decision.audience,
        advisor_context=decision.advisor_context,
        oracle_operation_contracts=decision.oracle_operation_contracts,
        advisor_cockpit=decision.advisor_cockpit,
        customer_response_control=decision.customer_response_control,
        human_review=decision.human_review,
        akio_commands=decision.akio_commands,
        audit=decision.audit,
        truth_boundaries=decision.truth_boundaries,
        production_readiness=decision.production_readiness,
        workflow_quality=quality,
        advisor_action_plan=action_plan,
    )


def apply_human_review_decision(
    original_decision: dict[str, Any],
    *,
    human_decision: HumanDecision,
    reviewer_id: str,
    edited_response: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Create an immutable review outcome envelope.

    This deliberately does not mutate the decision. In production this event
    should be appended to the audit store and pushed back to Akio.
    """
    if not reviewer_id or len(reviewer_id.strip()) < 3:
        raise ValueError("reviewer_id_required")
    ticket = original_decision.get("human_review", {}) if isinstance(original_decision, dict) else {}
    if human_decision == HumanDecision.APPROVE and edited_response:
        final_response = edited_response
    elif human_decision == HumanDecision.APPROVE:
        final_response = original_decision.get("customer_response_control", {}).get("response", "")
    elif human_decision == HumanDecision.EDIT_REQUIRED:
        final_response = edited_response or ""
    else:
        final_response = ""

    return {
        "review_event_id": str(uuid.uuid4()),
        "ticket_id": ticket.get("ticket_id"),
        "decision": human_decision.value,
        "reviewer_ref_hash": _hash_ref(reviewer_id, prefix="reviewer"),
        "reason": reason[:1000],
        "final_response": final_response,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "akio_follow_up": {
            "action": "close_or_update_human_review_task",
            "payload": {
                "ticket_id": ticket.get("ticket_id"),
                "status": human_decision.value,
                "can_send_customer_response": human_decision == HumanDecision.APPROVE and bool(final_response),
            },
        },
    }


def apply_human_review_decision_to_stored_decision(
    stored_decision: dict[str, Any],
    *,
    ticket_id: str,
    human_decision: HumanDecision,
    reviewer_id: str,
    edited_response: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Review a server-side decision reference.

    The caller supplies only identifiers and the review action. The decision body
    must come from Sofia's server store, never from the client.
    """
    if not reviewer_id or len(reviewer_id.strip()) < 3:
        raise ValueError("reviewer_id_required")
    ticket = stored_decision.get("human_review", {}) if isinstance(stored_decision, dict) else {}
    expected_ticket = ticket.get("ticket_id")
    if not expected_ticket or expected_ticket != ticket_id:
        raise ValueError("review_ticket_not_found_for_decision")
    customer_control = stored_decision.get("customer_response_control", {}) if isinstance(stored_decision, dict) else {}
    if human_decision == HumanDecision.APPROVE and not edited_response and customer_control.get("blocked_reasons"):
        raise ValueError("blocked_customer_response_requires_edit_or_rejection")

    if human_decision == HumanDecision.APPROVE:
        final_response = edited_response or customer_control.get("response", "")
    elif human_decision == HumanDecision.EDIT_REQUIRED:
        final_response = edited_response or ""
    else:
        final_response = ""

    review_candidate = dict(stored_decision)
    if final_response:
        review_candidate["customer_response_control"] = {
            **customer_control,
            "response": final_response,
            "allowed_for_customer_send": human_decision == HumanDecision.APPROVE,
            "blocked_reasons": [] if edited_response and human_decision == HumanDecision.APPROVE else customer_control.get("blocked_reasons", []),
        }
    quality_gate = evaluate_decision_quality(review_candidate).to_dict()
    if human_decision == HumanDecision.APPROVE and quality_gate.get("status") == "fail":
        raise ValueError("quality_gate_failed_after_human_edit")

    return {
        "review_event_id": str(uuid.uuid4()),
        "ticket_id": ticket_id,
        "decision": human_decision.value,
        "reviewer_ref_hash": _hash_ref(reviewer_id, prefix="reviewer"),
        "reason": reason[:1000],
        "final_response": final_response,
        "quality_gate": quality_gate,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "akio_follow_up": {
            "action": "close_or_update_human_review_task",
            "payload": {
                "ticket_id": ticket_id,
                "status": human_decision.value,
                "can_send_customer_response": human_decision == HumanDecision.APPROVE and bool(final_response),
            },
        },
    }


SOFIA_E2E_PLAYBOOKS: list[dict[str, Any]] = [
    {
        "id": "advisor_first_claim_status",
        "name": "Conseiller augmenté pour statut remboursement",
        "flow": "Akio transcript -> Sofia classification/sentiment -> Arthus claim/status plan -> advisor cards -> human review if missing facts.",
        "success_metric": "Réponse plus rapide sans statut inventé ni montant non vérifié.",
    },
    {
        "id": "consumer_safe_self_service",
        "name": "Self-service assuré à risque contrôlé",
        "flow": "Question client -> RAG général -> réponse autorisée seulement si pas de donnée individuelle sensible.",
        "success_metric": "Déflection des FAQ sans fuite de données ni hallucination contractuelle.",
    },
    {
        "id": "backoffice_claim_research",
        "name": "Back-office dossier complexe",
        "flow": "Akio history + Arthus facts -> Sofia synthesis -> checklist -> draft reply -> supervisor validation.",
        "success_metric": "Synthèse exploitable, traçable, prête pour décision humaine.",
    },
]


__all__ = [
    "ArthusApiOperationContract",
    "CustomerResponseControl",
    "HumanDecision",
    "HumanReviewTicket",
    "SofiaAudience",
    "SofiaEndToEndDecision",
    "SOFIA_E2E_PLAYBOOKS",
    "apply_human_review_decision",
    "apply_human_review_decision_to_stored_decision",
    "build_sofia_e2e_decision",
]
