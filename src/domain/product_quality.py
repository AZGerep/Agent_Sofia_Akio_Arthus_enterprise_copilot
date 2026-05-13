"""Product-quality gates and feature roadmap for Sofia enterprise workflows.

This module is deliberately deterministic. It is the layer that prevents Sofia
from looking impressive in a demo while silently emitting unsafe or unusable
workflow decisions in production.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


class QualitySeverity(str, Enum):
    BLOCKER = "blocker"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class QualityFinding:
    code: str
    severity: QualitySeverity
    message: str
    remediation: str
    owner: Literal["sofia", "akio", "arthus", "human", "ops"] = "sofia"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "remediation": self.remediation,
            "owner": self.owner,
        }


@dataclass(frozen=True)
class WorkflowQualityReport:
    status: Literal["pass", "pass_with_warnings", "fail"]
    score: int
    blockers: list[QualityFinding] = field(default_factory=list)
    warnings: list[QualityFinding] = field(default_factory=list)
    infos: list[QualityFinding] = field(default_factory=list)
    release_gate: str = "staging_gate"
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": self.score,
            "release_gate": self.release_gate,
            "summary": self.summary,
            "blockers": [item.to_dict() for item in self.blockers],
            "warnings": [item.to_dict() for item in self.warnings],
            "infos": [item.to_dict() for item in self.infos],
        }


@dataclass(frozen=True)
class AdvisorActionPlan:
    immediate_script: str
    verification_steps: list[str]
    response_strategy: str
    escalation_steps: list[str]
    close_loop_steps: list[str]
    forbidden_actions: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "immediate_script": self.immediate_script,
            "verification_steps": self.verification_steps,
            "response_strategy": self.response_strategy,
            "escalation_steps": self.escalation_steps,
            "close_loop_steps": self.close_loop_steps,
            "forbidden_actions": self.forbidden_actions,
        }


RAW_PII_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b[12]\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{3}\s?\d{3}\s?\d{2}\b"),  # NIR-like
    re.compile(r"\b(?:\+33|0)[1-9](?:[ .-]?\d{2}){4}\b"),
    re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE),
)


def _finding(code: str, severity: QualitySeverity, message: str, remediation: str, owner: Literal["sofia", "akio", "arthus", "human", "ops"] = "sofia") -> QualityFinding:
    return QualityFinding(code=code, severity=severity, message=message, remediation=remediation, owner=owner)


def _get(decision: dict[str, Any], key: str) -> dict[str, Any]:
    value = decision.get(key)
    return value if isinstance(value, dict) else {}


def _commands(decision: dict[str, Any]) -> list[dict[str, Any]]:
    value = decision.get("akio_commands")
    return value if isinstance(value, list) else []


def _command_names(decision: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for command in _commands(decision):
        if isinstance(command, dict) and command.get("action"):
            names.add(str(command["action"]))
    return names


def _contains_raw_pii(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in RAW_PII_PATTERNS)


def evaluate_decision_quality(decision: dict[str, Any]) -> WorkflowQualityReport:
    """Evaluate one Sofia decision against non-negotiable production invariants."""
    blockers: list[QualityFinding] = []
    warnings: list[QualityFinding] = []
    infos: list[QualityFinding] = []

    customer = _get(decision, "customer_response_control")
    review = _get(decision, "human_review")
    audit = _get(decision, "audit")
    advisor_context = _get(decision, "advisor_context")
    lookup_plan = _get(advisor_context, "arthus_lookup_plan")
    classification = _get(advisor_context, "classification")
    command_names = _command_names(decision)

    blocked_reasons = customer.get("blocked_reasons") if isinstance(customer.get("blocked_reasons"), list) else []
    contracts = decision.get("oracle_operation_contracts") if isinstance(decision.get("oracle_operation_contracts"), list) else []
    arthus_facts = advisor_context.get("arthus_facts") if isinstance(advisor_context.get("arthus_facts"), list) else []
    response = str(customer.get("response") or "")

    if not decision.get("decision_id"):
        blockers.append(_finding("missing_decision_id", QualitySeverity.BLOCKER, "La décision Sofia n'a pas d'identifiant serveur.", "Générer et persister un decision_id avant toute review humaine."))

    if customer.get("allowed_for_customer_send") and blocked_reasons:
        blockers.append(_finding("customer_send_with_blockers", QualitySeverity.BLOCKER, "La réponse est marquée envoyable alors que des blockers existent.", "Forcer allowed_for_customer_send=false tant que les blockers ne sont pas résolus."))

    if contracts and not arthus_facts and customer.get("allowed_for_customer_send"):
        blockers.append(_finding("personalized_answer_without_arthus", QualitySeverity.BLOCKER, "Une réponse personnalisée nécessitant Arthus est envoyable sans faits Arthus.", "Interroger l'adapter Arthus serveur ou bloquer l'envoi client.", owner="arthus"))

    if review.get("required") and "create_human_review_task" not in command_names:
        blockers.append(_finding("missing_human_review_command", QualitySeverity.BLOCKER, "La review humaine est requise mais aucune commande Akio ne crée la tâche.", "Ajouter create_human_review_task dans les commandes Akio." , owner="akio"))

    if not audit.get("event_id") or not audit.get("interaction_id_hash"):
        blockers.append(_finding("incomplete_audit", QualitySeverity.BLOCKER, "L'enveloppe d'audit est incomplète.", "Persister event_id, interaction_id_hash, risk_score, boundaries et retention policy.", owner="ops"))

    if response and _contains_raw_pii(response):
        blockers.append(_finding("raw_pii_in_response", QualitySeverity.BLOCKER, "La réponse contient une donnée personnelle brute détectable.", "Scrubber la réponse et conserver les données individuelles dans Akio/Arthus."))

    if customer.get("visible_to_advisor") and "display_advisor_cards" not in command_names:
        warnings.append(_finding("advisor_visible_without_cards", QualitySeverity.WARNING, "La décision est visible conseiller mais aucune carte n'est poussée.", "Pousser display_advisor_cards pour rendre Sofia actionnable.", owner="akio"))

    if contracts and not lookup_plan.get("operations"):
        warnings.append(_finding("oracle_contract_without_lookup_plan", QualitySeverity.WARNING, "Des contrats Oracle existent mais le plan de lookup n'est pas exposé au conseiller.", "Exposer les opérations Arthus à vérifier." , owner="arthus"))

    if review.get("required") and not review.get("sla_minutes"):
        warnings.append(_finding("human_review_without_sla", QualitySeverity.WARNING, "Une validation humaine est requise sans SLA.", "Définir un SLA selon la sévérité." , owner="human"))

    if not customer.get("grounding"):
        warnings.append(_finding("missing_grounding", QualitySeverity.WARNING, "La réponse n'a pas d'indicateur de grounding.", "Évaluer groundedness et sources avant affichage."))

    if classification.get("risk_flags") and not review.get("required"):
        warnings.append(_finding("risk_flags_without_review", QualitySeverity.WARNING, "Des risk flags existent sans review humaine obligatoire.", "Vérifier les seuils de risque et les exceptions métier."))

    if not contracts:
        infos.append(_finding("general_answer_no_arthus_needed", QualitySeverity.INFO, "Aucun appel Arthus n'est requis pour cette décision.", "Autoriser seulement les réponses générales sourcées."))

    score = 100 - (len(blockers) * 30) - (len(warnings) * 8)
    score = max(0, min(100, score))
    if blockers:
        status: Literal["pass", "pass_with_warnings", "fail"] = "fail"
    elif warnings:
        status = "pass_with_warnings"
    else:
        status = "pass"

    summary = "Décision bloquée par le quality gate Sofia." if blockers else "Décision exploitable avec réserves." if warnings else "Décision conforme aux invariants Sofia."
    return WorkflowQualityReport(status=status, score=score, blockers=blockers, warnings=warnings, infos=infos, summary=summary)


def build_advisor_action_plan(decision: dict[str, Any]) -> AdvisorActionPlan:
    customer = _get(decision, "customer_response_control")
    review = _get(decision, "human_review")
    advisor_context = _get(decision, "advisor_context")
    lookup_plan = _get(advisor_context, "arthus_lookup_plan")
    sentiment = _get(advisor_context, "sentiment")
    classification = _get(advisor_context, "classification")

    urgency = sentiment.get("urgency") or "normal"
    if urgency in {"high", "critical"}:
        script = "Je comprends que la situation soit urgente. Je vais d'abord sécuriser votre demande et vérifier les faits avant de vous répondre."
    elif sentiment.get("label") in {"negative", "very_negative"}:
        script = "Je comprends votre mécontentement. Je vais reprendre les éléments avec vous et vérifier le dossier avant toute confirmation."
    else:
        script = "Je vais vous accompagner et vérifier les éléments nécessaires pour vous donner une réponse fiable."

    missing = lookup_plan.get("missing_identifiers") if isinstance(lookup_plan.get("missing_identifiers"), list) else []
    operations = lookup_plan.get("operations") if isinstance(lookup_plan.get("operations"), list) else []
    verification = ["Vérifier que l'interaction Akio est rattachée au bon contact ou dossier."]
    verification.extend(f"Collecter l'identifiant manquant: {item}." for item in missing)
    verification.extend(f"Exécuter l'opération Arthus allow-listée: {op.get('object_type', 'unknown')} / {op.get('purpose', 'read')}." for op in operations if isinstance(op, dict))
    if not operations:
        verification.append("Utiliser uniquement la base documentaire/RAG pour une réponse générale.")

    blocked = customer.get("blocked_reasons") if isinstance(customer.get("blocked_reasons"), list) else []
    if blocked:
        strategy = "Ne pas envoyer la réponse au client. Utiliser le brouillon comme support interne et résoudre les blockers."
    elif customer.get("allowed_for_customer_send"):
        strategy = "Réponse envoyable après relecture conseiller; conserver les sources et la synthèse dans Akio."
    else:
        strategy = "Réponse conseiller uniquement; demander validation humaine si le doute persiste."

    escalation = []
    if review.get("required"):
        escalation.append(f"Créer ou suivre le ticket de validation humaine {review.get('ticket_id')} dans la file {review.get('queue')}.")
        escalation.append(f"Respecter le SLA de {review.get('sla_minutes')} minutes et tracer la décision finale.")
    else:
        escalation.append("Pas d'escalade obligatoire; escalader si le client conteste ou si une donnée Arthus manque.")

    close_loop = [
        "Attacher le résumé Sofia dans Akio, pas le transcript complet si inutile.",
        "Tracer la réponse finale, les sources utilisées et la décision humaine éventuelle.",
        "Marquer le cas pour feedback qualité si le conseiller modifie fortement le brouillon.",
    ]

    forbidden = [
        "Ne pas annoncer de montant, statut ou refus sans fait Arthus vérifié.",
        "Ne pas copier de NIR, email, téléphone ou donnée santé brute dans Sofia.",
        "Ne pas présenter le sentiment comme une vérité; c'est un signal d'aide conseiller.",
    ]
    if classification.get("route") == "retirement":
        forbidden.append("Ne pas transformer une explication retraite/prévoyance en conseil financier personnalisé.")

    return AdvisorActionPlan(
        immediate_script=script,
        verification_steps=verification,
        response_strategy=strategy,
        escalation_steps=escalation,
        close_loop_steps=close_loop,
        forbidden_actions=forbidden,
    )


RECOMMENDED_FEATURE_ROADMAP: list[dict[str, Any]] = [
    {
        "priority": "P0",
        "feature": "Quality gate décisionnel Sofia",
        "why": "Empêche les réponses envoyables malgré des blockers, l'absence Arthus ou une review manquante.",
        "value": "rend Sofia fiable et défendable devant DSI/RSSI/DPO",
        "status": "implemented_core",
    },
    {
        "priority": "P0",
        "feature": "Plan d'action conseiller structuré",
        "why": "Transforme une analyse IA en étapes opérationnelles utilisables dans Akio.",
        "value": "conseiller plus rapide, plus empathique, moins risqué",
        "status": "implemented_core",
    },
    {
        "priority": "P0",
        "feature": "Lifecycle review humaine complet",
        "why": "Il faut assigner, approuver, rejeter, éditer, mesurer SLA et tracer la décision finale.",
        "value": "réduit le risque juridique et opérationnel",
        "status": "partially_implemented_without_real_queue_connector",
    },
    {
        "priority": "P1",
        "feature": "Feedback conseiller sur chaque suggestion",
        "why": "Mesure si Sofia aide réellement ou produit du bruit.",
        "value": "amélioration continue et adoption métier",
        "status": "recommended_next",
    },
    {
        "priority": "P1",
        "feature": "Golden dataset Akio/Arthus anonymisé",
        "why": "Les tests doivent refléter les vrais appels, mails et dossiers GEREP.",
        "value": "évite les régressions silencieuses",
        "status": "recommended_next",
    },
    {
        "priority": "P1",
        "feature": "Dashboard qualité et SLA",
        "why": "Suivre taux de blocage, escalade, modification humaine, latence et satisfaction conseiller.",
        "value": "pilotage production par métriques",
        "status": "recommended_next",
    },
    {
        "priority": "P2",
        "feature": "Agent vocal autonome limité FAQ",
        "why": "Utile seulement après stabilisation du copilote conseiller et des garde-fous.",
        "value": "déflection bas risque",
        "status": "defer_until_p0_p1_green",
    },
    {
        "priority": "P2",
        "feature": "Next-best-action prédictif",
        "why": "À baser sur historique réel et feedback, pas sur intuition de prompt.",
        "value": "productivité avancée back-office/conseiller",
        "status": "defer_until_data_ready",
    },
]


def get_recommended_feature_roadmap() -> list[dict[str, Any]]:
    return RECOMMENDED_FEATURE_ROADMAP


__all__ = [
    "AdvisorActionPlan",
    "QualityFinding",
    "QualitySeverity",
    "WorkflowQualityReport",
    "build_advisor_action_plan",
    "evaluate_decision_quality",
    "get_recommended_feature_roadmap",
]
