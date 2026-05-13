"""Safe response composition and grounding checks for Sofia."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from src.domain.business import BusinessClassification, BusinessRoute

SOURCE_RE = re.compile(r"\[Source:\s*([^\]]+)\]")
PROMISE_PATTERNS = re.compile(
    r"\b(rembours[ée]?[es]?\s+à\s+\d+|pris[e]?\s+en\s+charge\s+à\s+\d+|garanti[e]?\s+à\s+\d+|vous\s+aurez\s+droit\s+à)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GroundingEvaluation:
    score: float
    citations: list[str]
    missing_citations: bool
    risky_claim_detected: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 3),
            "citations": self.citations,
            "missing_citations": self.missing_citations,
            "risky_claim_detected": self.risky_claim_detected,
        }


def extract_citations(text: str) -> list[str]:
    return sorted(set(match.strip() for match in SOURCE_RE.findall(text or "") if match.strip()))


def evaluate_groundedness(answer: str, context: str) -> GroundingEvaluation:
    citations = extract_citations(answer)
    context_sources = set(extract_citations(context))
    risky = bool(PROMISE_PATTERNS.search(answer or ""))
    missing = bool(context.strip()) and not citations
    if not context.strip():
        score = 0.25 if not risky else 0.0
    elif citations and all(citation in context_sources for citation in citations):
        score = 0.95 if not risky else 0.75
    elif citations:
        score = 0.65
    else:
        score = 0.45 if not risky else 0.2
    return GroundingEvaluation(score=score, citations=citations, missing_citations=missing, risky_claim_detected=risky)


def _source_line(context: str) -> str:
    sources = extract_citations(context)
    if not sources:
        return "Source disponible : aucune source contractuelle précise n'a été récupérée."
    return "Sources utilisées : " + ", ".join(f"[Source: {source}]" for source in sources[:5])


def _route_intro(classification: BusinessClassification) -> str:
    if classification.route == BusinessRoute.HEALTH:
        return "J'ai identifié une demande Santé."
    if classification.route == BusinessRoute.RETIREMENT:
        return "J'ai identifié une demande Retraite / Prévoyance."
    return "J'ai identifié une demande générale qui mérite clarification métier."


def _business_guidance(classification: BusinessClassification) -> list[str]:
    intent = classification.intent
    route = classification.route
    if route == BusinessRoute.HEALTH:
        if intent == "claim_status":
            return [
                "Pour un remboursement précis, il faut vérifier le dossier dans le système de gestion avant d'annoncer un statut définitif.",
                "Je peux expliquer le processus : réception des justificatifs, contrôle des droits, calcul selon le contrat, puis paiement ou demande de complément.",
            ]
        if intent == "network_orientation":
            return [
                "Pour un opticien ou dentiste partenaire, il faut vérifier le réseau applicable au contrat et la localisation.",
                "Sans confirmation réseau, je ne dois pas promettre un reste à charge ou une prise en charge automatique.",
            ]
        return [
            "Le niveau de remboursement dépend du contrat, de la base Sécurité sociale, du tableau de garanties et des justificatifs fournis.",
            "Je peux donner une explication générale, mais le montant exact doit venir d'une source contractuelle ou d'une vérification conseiller.",
        ]
    if route == BusinessRoute.RETIREMENT:
        if intent in {"retirement_projection", "arbitrage_simulation"}:
            return [
                "Toute simulation retraite ou arbitrage doit rester indicative : elle ne vaut pas conseil financier personnalisé.",
                "Les hypothèses, supports, frais, horizon et profil de risque doivent être validés avec un conseiller compétent.",
            ]
        return [
            "Les droits en prévoyance/retraite dépendent du contrat collectif, des conditions d'ouverture de droits et des justificatifs.",
            "Une situation d'invalidité, décès, litige ou arrêt de travail doit être relue par un expert métier avant décision.",
        ]
    return [
        "Je dois clarifier si la demande concerne la Santé, la Prévoyance ou la Retraite pour éviter une réponse hors périmètre.",
        "Je peux préparer la demande et identifier les informations nécessaires pour un conseiller.",
    ]


def build_safe_business_answer(query: str, classification: BusinessClassification, context: str = "") -> str:
    """Build an answer that is useful without inventing contractual facts."""
    guidance = _business_guidance(classification)
    lines = [
        _route_intro(classification),
        "",
        "Ce que je peux répondre avec prudence :",
    ]
    lines.extend(f"- {item}" for item in guidance)

    if classification.entities:
        entity_bits = []
        for key, values in classification.entities.items():
            entity_bits.append(f"{key}={', '.join(values[:3])}")
        lines.extend(["", "Éléments détectés :", f"- { '; '.join(entity_bits) }"])

    lines.extend(["", "Prochaine action recommandée :"])
    if classification.escalation.required:
        lines.append(f"- Transférer à la file `{classification.escalation.queue}` : {classification.escalation.reason}.")
    elif classification.route == BusinessRoute.GENERAL:
        lines.append("- Demander si le sujet concerne Santé, Prévoyance ou Retraite, puis relancer la recherche documentaire.")
    else:
        lines.append("- Rechercher la notice ou le tableau de garanties du contrat concerné avant de confirmer une réponse définitive.")

    lines.extend(["", _source_line(context)])
    lines.append("")
    lines.append("Limite : je ne remplace pas le système de gestion ni la validation d'un conseiller sur un cas individuel.")
    return "\n".join(lines)


def enforce_grounding(answer: str, context: str, classification: BusinessClassification) -> str:
    """Append a safety note when an answer is under-grounded or operationally risky."""
    evaluation = evaluate_groundedness(answer, context)
    needs_note = evaluation.missing_citations or evaluation.risky_claim_detected or classification.escalation.required
    if not needs_note:
        return answer
    note = (
        "\n\nNote de prudence Sofia : cette réponse doit être validée par un conseiller avant toute décision "
        "si elle concerne un dossier individuel, un montant, une garantie exacte ou une situation sensible."
    )
    if note.strip() in answer:
        return answer
    return answer + note
