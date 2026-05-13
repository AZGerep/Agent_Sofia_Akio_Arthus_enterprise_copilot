"""Safety policy for Sofia semantic cache.

Default posture: do not cache unless the request is proven generic, non-PII and
non-personalized. This protects health/providence/retirement interactions from
cross-customer leakage.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from src.domain.privacy_redaction import detect_pii

RISKY_INTENTS = {
    "claim_status",
    "reimbursement_status",
    "reimbursement",
    "complaint",
    "death",
    "disability",
    "retirement_simulation",
    "personal_retirement_projection",
    "individual_contract",
    "case_followup",
}
RISKY_TERMS = {
    "dossier",
    "remboursement",
    "remboursé",
    "rembourse",
    "rembourser",
    "statut",
    "réclamation",
    "reclamation",
    "invalidité",
    "invalidite",
    "décès",
    "deces",
    "montant exact",
    "numéro",
    "numero",
}


@dataclass(frozen=True)
class CachePolicyDecision:
    allowed: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    cache_key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "reasons": list(self.reasons), "cache_key": self.cache_key}


def evaluate_cache_policy(
    query: str,
    *,
    answer: str | None = None,
    tenant_id: str = "default",
    business_domain: str = "general",
    intent: str = "general_faq",
    audience: str = "general",
    risk_level: str = "low",
    knowledge_version: str = "local-v1",
    has_arthus_facts: bool = False,
    human_review_required: bool = False,
    grounding_score: float | None = None,
) -> CachePolicyDecision:
    reasons: list[str] = []
    q = (query or "").lower()
    text = f"{query}\n{answer or ''}"
    if detect_pii(text):
        reasons.append("pii_detected")
    if intent in RISKY_INTENTS:
        reasons.append("risky_intent")
    if any(term in q for term in RISKY_TERMS):
        reasons.append("risky_term")
    if has_arthus_facts:
        reasons.append("arthus_facts_present")
    if human_review_required:
        reasons.append("human_review_required")
    if risk_level not in {"none", "low"}:
        reasons.append("risk_level_not_low")
    if audience not in {"general", "advisor_education", "faq"}:
        reasons.append("audience_not_cache_safe")
    if grounding_score is not None and grounding_score < 0.65:
        reasons.append("grounding_too_low")
    if reasons:
        return CachePolicyDecision(False, tuple(dict.fromkeys(reasons)), None)
    normalized = " ".join(q.split())
    raw_key = "|".join([tenant_id, business_domain, intent, audience, risk_level, knowledge_version, normalized])
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return CachePolicyDecision(True, tuple(), f"sofia_cache:{digest}")
