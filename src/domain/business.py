"""Deterministic business intelligence for Sofia.

This module is deliberately model-free. It gives the LangGraph workflow a stable
business backbone before any LLM is called: route, intent, risk, entities,
escalation and suggested actions. In production, this kind of deterministic
pre-processing prevents a generic LLM from becoming the system of record.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable


class BusinessRoute(str, Enum):
    HEALTH = "health"
    RETIREMENT = "retirement"
    GENERAL = "general"
    BLOCKED = "blocked"
    DEGRADE = "degrade"


@dataclass(frozen=True)
class EscalationDecision:
    required: bool
    reason: str = ""
    queue: str = "standard"
    severity: str = "low"

    def to_dict(self) -> dict[str, Any]:
        return {
            "required": self.required,
            "reason": self.reason,
            "queue": self.queue,
            "severity": self.severity,
        }


@dataclass(frozen=True)
class BusinessClassification:
    route: BusinessRoute
    intent: str
    confidence: float
    entities: dict[str, list[str]] = field(default_factory=dict)
    risk_flags: list[str] = field(default_factory=list)
    escalation: EscalationDecision = field(default_factory=lambda: EscalationDecision(False))
    suggested_actions: list[str] = field(default_factory=list)
    reasoning: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "route": self.route.value,
            "intent": self.intent,
            "confidence": round(self.confidence, 3),
            "entities": self.entities,
            "risk_flags": self.risk_flags,
            "escalation": self.escalation.to_dict(),
            "suggested_actions": self.suggested_actions,
            "reasoning": self.reasoning,
        }


ACCENT_TRANSLATION = str.maketrans({"œ": "oe", "æ": "ae", "’": "'", "`": "'", "´": "'"})
TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_'-]*", re.IGNORECASE)
CLAIM_RE = re.compile(r"\b(?:sinistre|dossier|demande|claim|remboursement\s+n[°o]?)\s*(?:n[°o]\s*)?([a-z0-9][a-z0-9-]{4,})\b", re.I)
POSTAL_RE = re.compile(r"\b(?:0[1-9]|[1-8]\d|9[0-8])\d{3}\b")
EURO_RE = re.compile(r"\b\d+(?:[,.]\d{1,2})?\s*(?:€|eur|euros)\b", re.I)
PERCENT_RE = re.compile(r"\b\d+(?:[,.]\d+)?\s*%\b")

HEALTH_TERMS = {
    "sante", "remboursement", "rembourser", "garantie", "mutuelle", "dentaire", "dentiste",
    "optique", "opticien", "lunettes", "hospitalisation", "consultation", "tiers", "payant",
    "decompte", "teletransmission", "securite", "sociale", "orthodontie", "prothese", "implant",
    "lentilles", "audioprothese", "pharmacie", "osteopathe", "medecin", "forfait",
}

RETIREMENT_TERMS = {
    "retraite", "prevoyance", "pension", "incapacite", "invalidite", "deces", "arret", "travail",
    "epargne", "per", "article", "83", "arbitrage", "rente", "capital", "beneficiaire", "cotisation",
    "portabilite", "ij", "indemnite", "maintien", "salaire", "garantie", "reversion",
    "fonds", "arbitrer", "allocation", "profil", "dynamique", "prudent", "support",
}

INTENT_PATTERNS: dict[str, set[str]] = {
    "claim_status": {"statut", "suivi", "ou", "en", "est", "remboursement", "dossier", "demande", "delai"},
    "coverage_explanation": {"garantie", "couvert", "prise", "charge", "rembourse", "tableau", "notice", "contrat"},
    "network_orientation": {"opticien", "dentaire", "reseau", "partenaire", "proche", "itelis", "santeclair"},
    "document_search": {"trouve", "chercher", "document", "notice", "contrat", "pdf", "page", "source"},
    "retirement_projection": {"projection", "simuler", "simulation", "estimation", "retraite", "capital", "rente"},
    "arbitrage_simulation": {"arbitrage", "fonds", "allocation", "risque", "profil", "dynamique", "prudent"},
    "beneficiary_update": {"beneficiaire", "clause", "modifier", "changement", "ayant", "droit"},
    "complaint": {"reclamation", "plainte", "inadmissible", "contester", "refus", "refuse", "refusee", "refusé", "refusée", "litige", "mecontent", "scandale", "avocat"},
    "human_handoff": {"conseiller", "humain", "appeler", "rdv", "rendez", "vous", "urgence", "responsable", "manager", "superieur"},
}

HIGH_RISK_TERMS = {
    "suicide", "depression", "cancer", "handicap", "invalidite", "deces", "plainte", "inadmissible", "avocat",
    "tribunal", "contentieux", "urgence", "escroquerie", "fraude", "medical", "diagnostic",
}

PERSONAL_DATA_TERMS = {
    "numero", "secu", "securite sociale", "iban", "rib", "adresse", "telephone", "email", "date de naissance",
}


def normalise_text(text: str) -> str:
    """Lowercase and remove accents without destroying French business terms."""
    cleaned = (text or "").translate(ACCENT_TRANSLATION).lower()
    return "".join(ch for ch in unicodedata.normalize("NFKD", cleaned) if not unicodedata.combining(ch))


def tokenise(text: str) -> set[str]:
    return {match.group(0).strip("'-_") for match in TOKEN_RE.finditer(normalise_text(text)) if match.group(0).strip("'-_")}


def _score(tokens: set[str], lexicon: Iterable[str]) -> float:
    if not tokens:
        return 0.0
    lexicon_normalized = {normalise_text(term) for term in lexicon}
    hits = tokens & lexicon_normalized
    return min(1.0, len(hits) / 4.0)


def _extract_entities(query: str) -> dict[str, list[str]]:
    normalized = normalise_text(query)
    entities: dict[str, list[str]] = {}
    claims = sorted(set(CLAIM_RE.findall(normalized)))
    if claims:
        entities["claim_ids"] = claims
    postal_codes = sorted(set(POSTAL_RE.findall(normalized)))
    if postal_codes:
        entities["postal_codes"] = postal_codes
    amounts = sorted(set(match.group(0) for match in EURO_RE.finditer(query)))
    if amounts:
        entities["amounts"] = amounts
    percentages = sorted(set(match.group(0) for match in PERCENT_RE.finditer(query)))
    if percentages:
        entities["percentages"] = percentages
    return entities


def _intent_from_tokens(tokens: set[str], route: BusinessRoute) -> tuple[str, float, str]:
    # High-precision overrides first. This avoids weak generic words such as
    # "vous" or "dentaire" hijacking the intent.
    human_terms = {"conseiller", "humain", "appeler", "rdv", "rendez", "responsable", "manager", "superieur"}
    network_terms = {"reseau", "partenaire", "proche", "opticien", "santeclair", "itelis"}
    coverage_terms = {"garantie", "couvert", "couverte", "prise", "charge", "rembourse", "remboursez", "tableau", "notice", "contrat", "fonctionne", "documents"}
    claim_terms = {"statut", "suivi", "dossier", "demande", "delai", "attends", "attente"}
    arbitrage_terms = {"arbitrage", "arbitrer", "fonds", "allocation", "profil", "dynamique", "prudent", "vendre", "acheter"}

    if tokens & human_terms:
        return "human_handoff", 0.9, "intent_high_precision_human_terms"
    if tokens & arbitrage_terms and route in {BusinessRoute.RETIREMENT, BusinessRoute.GENERAL}:
        return "arbitrage_simulation", 0.85, "intent_high_precision_arbitrage_terms"
    if tokens & network_terms:
        return "network_orientation", 0.85, "intent_high_precision_network_terms"
    if tokens & claim_terms and ("remboursement" in tokens or "dossier" in tokens or "demande" in tokens):
        return "claim_status", 0.82, "intent_high_precision_claim_terms"
    if tokens & coverage_terms:
        return "coverage_explanation", 0.8, "intent_high_precision_coverage_terms"

    best_intent = "general_question"
    best_score = 0.0
    for intent, keywords in INTENT_PATTERNS.items():
        # The generic human_handoff lexicon includes "vous" for legacy reasons;
        # only score it if a real handoff word exists.
        if intent == "human_handoff" and not (tokens & human_terms):
            continue
        overlap = tokens & {normalise_text(keyword) for keyword in keywords}
        score = len(overlap) / max(len(keywords), 1)
        if score > best_score:
            best_intent = intent
            best_score = score

    if route == BusinessRoute.HEALTH and best_intent == "general_question":
        best_intent = "coverage_explanation"
        best_score = max(best_score, 0.35)
    elif route == BusinessRoute.RETIREMENT and best_intent == "general_question":
        best_intent = "retirement_projection" if "retraite" in tokens else "coverage_explanation"
        best_score = max(best_score, 0.35)

    return best_intent, min(1.0, best_score + 0.35), f"intent_keyword_score={best_score:.2f}"


def _risk_flags(query: str, tokens: set[str], entities: dict[str, list[str]]) -> list[str]:
    normalized = normalise_text(query)
    flags: list[str] = []
    if tokens & HIGH_RISK_TERMS:
        flags.append("sensitive_or_disputed_case")
    if any(term in normalized for term in PERSONAL_DATA_TERMS):
        flags.append("personal_data_present")
    if entities.get("claim_ids"):
        flags.append("individual_case")
    if "combien" in tokens and ({"rembourse", "remboursement", "remboursez", "rembourser"} & tokens) and not entities.get("percentages"):
        flags.append("exact_benefit_requested")
    if {"conseil", "acheter", "vendre", "fonds"} & tokens and {"retraite", "per", "arbitrage"} & tokens:
        flags.append("regulated_financial_advice")
    if {"responsable", "manager", "superieur", "humain", "conseiller"} & tokens:
        flags.append("human_requested")
    return sorted(set(flags))


def _escalation_for(intent: str, risk_flags: list[str], tokens: set[str]) -> EscalationDecision:
    if "sensitive_or_disputed_case" in risk_flags:
        return EscalationDecision(True, "sensitive_or_disputed_case", queue="expert_backoffice", severity="high")
    if "regulated_financial_advice" in risk_flags:
        return EscalationDecision(True, "regulated_financial_advice", queue="retirement_advisor", severity="high")
    if "human_requested" in risk_flags:
        return EscalationDecision(True, "user_requested_human", queue="front_office", severity="low")
    if intent == "complaint":
        return EscalationDecision(True, "complaint_or_dispute", queue="claims_or_complaints", severity="medium")
    if "exact_benefit_requested" in risk_flags:
        return EscalationDecision(True, "exact_benefit_requires_contract_verification", queue="backoffice", severity="medium")
    if "human_handoff" in intent or "conseiller" in tokens:
        return EscalationDecision(True, "user_requested_human", queue="front_office", severity="low")
    if "individual_case" in risk_flags:
        return EscalationDecision(True, "individual_case_requires_system_verification", queue="backoffice", severity="medium")
    return EscalationDecision(False)


def _actions_for(route: BusinessRoute, intent: str, entities: dict[str, list[str]], escalation: EscalationDecision) -> list[str]:
    actions: list[str] = []
    if route == BusinessRoute.HEALTH:
        actions.append("retrieve_health_contract_context")
        if intent == "claim_status" or entities.get("claim_ids"):
            actions.append("verify_claim_status_before_answer")
        if intent == "network_orientation":
            actions.append("suggest_partner_network_verification")
    elif route == BusinessRoute.RETIREMENT:
        actions.append("retrieve_retirement_or_providence_context")
        if intent in {"retirement_projection", "arbitrage_simulation"}:
            actions.append("mark_simulation_as_indicative")
    else:
        actions.append("clarify_business_domain")

    if escalation.required:
        actions.append(f"handoff_to_{escalation.queue}")
    return actions


def classify_business_query(query: str, metadata: dict[str, Any] | None = None) -> BusinessClassification:
    """Classify a user request before LLM generation.

    The goal is not perfect NLU. The goal is deterministic business safety:
    never route a health claim as investment advice, never treat a dispute as a
    self-service FAQ, and always expose why the route was selected.
    """
    metadata = metadata or {}
    tokens = tokenise(query)
    dnis = normalise_text(str(metadata.get("dnis", "")))
    ivr = normalise_text(str(metadata.get("ivr", ""))).strip()

    if "health" in dnis or "sante" in dnis or ivr == "1":
        route = BusinessRoute.HEALTH
        route_confidence = 0.9
        route_reason = "metadata"
    elif "retire" in dnis or "retraite" in dnis or "prevoyance" in dnis or ivr == "2":
        route = BusinessRoute.RETIREMENT
        route_confidence = 0.9
        route_reason = "metadata"
    else:
        health_score = _score(tokens, HEALTH_TERMS)
        retirement_score = _score(tokens, RETIREMENT_TERMS)
        if health_score > retirement_score and health_score >= 0.25:
            route = BusinessRoute.HEALTH
            route_confidence = 0.55 + health_score * 0.4
            route_reason = f"health_keywords={health_score:.2f}"
        elif retirement_score > health_score and retirement_score >= 0.25:
            route = BusinessRoute.RETIREMENT
            route_confidence = 0.55 + retirement_score * 0.4
            route_reason = f"retirement_keywords={retirement_score:.2f}"
        elif health_score == retirement_score and health_score >= 0.25:
            route = BusinessRoute.GENERAL
            route_confidence = 0.45
            route_reason = "ambiguous_health_retirement_keywords"
        else:
            route = BusinessRoute.GENERAL
            route_confidence = 0.35
            route_reason = "insufficient_business_signal"

    intent, intent_confidence, intent_reason = _intent_from_tokens(tokens, route)
    entities = _extract_entities(query)
    risk_flags = _risk_flags(query, tokens, entities)
    escalation = _escalation_for(intent, risk_flags, tokens)
    confidence = min(1.0, (route_confidence * 0.65) + (intent_confidence * 0.35))
    actions = _actions_for(route, intent, entities, escalation)

    return BusinessClassification(
        route=route,
        intent=intent,
        confidence=confidence,
        entities=entities,
        risk_flags=risk_flags,
        escalation=escalation,
        suggested_actions=actions,
        reasoning=f"route={route_reason}; {intent_reason}",
    )
