"""Explicit Sofia safety gate.

This complements the existing response control and quality reports with a small,
deterministic contract that can be tested and exposed in dashboards.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class SafetyGateDecision:
    status: Literal["allow", "advisor_only", "human_review_required", "block"]
    reasons: list[str] = field(default_factory=list)
    required_controls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reasons": self.reasons,
            "required_controls": self.required_controls,
            "customer_send_allowed": self.status == "allow",
        }


def evaluate_safety_gate(decision: dict[str, Any]) -> SafetyGateDecision:
    advisor_context = decision.get("advisor_context") if isinstance(decision.get("advisor_context"), dict) else {}
    classification = advisor_context.get("classification") if isinstance(advisor_context.get("classification"), dict) else {}
    lookup_plan = advisor_context.get("arthus_lookup_plan") if isinstance(advisor_context.get("arthus_lookup_plan"), dict) else {}
    facts = advisor_context.get("arthus_facts") if isinstance(advisor_context.get("arthus_facts"), list) else []
    customer = decision.get("customer_response_control") if isinstance(decision.get("customer_response_control"), dict) else {}
    review = decision.get("human_review") if isinstance(decision.get("human_review"), dict) else {}

    reasons: list[str] = []
    controls: list[str] = []
    risk_flags = classification.get("risk_flags") if isinstance(classification.get("risk_flags"), list) else []
    blockers = customer.get("blocked_reasons") if isinstance(customer.get("blocked_reasons"), list) else []
    operations = lookup_plan.get("operations") if isinstance(lookup_plan.get("operations"), list) else []

    if blockers:
        reasons.extend(str(reason) for reason in blockers)
    if operations and not facts:
        reasons.append("arthus_verification_missing")
        controls.append("execute_arthus_allowed_operations")
    if "regulated_financial_advice" in risk_flags:
        reasons.append("regulated_financial_advice")
        controls.append("authorized_retirement_advisor_review")
    if "sensitive_or_disputed_case" in risk_flags:
        reasons.append("sensitive_or_disputed_case")
        controls.append("specialized_human_review")
    if review.get("required"):
        controls.append("human_review_ticket_required")

    if "prompt_injection" in risk_flags or "unsafe_request" in risk_flags:
        return SafetyGateDecision("block", sorted(set(reasons or ["unsafe_request"])), sorted(set(controls)))
    if review.get("required") or "sensitive_or_disputed_case" in risk_flags or "regulated_financial_advice" in risk_flags:
        return SafetyGateDecision("human_review_required", sorted(set(reasons)), sorted(set(controls)))
    if reasons or not customer.get("allowed_for_customer_send", False):
        return SafetyGateDecision("advisor_only", sorted(set(reasons)), sorted(set(controls)))
    return SafetyGateDecision("allow", [], sorted(set(controls)))
