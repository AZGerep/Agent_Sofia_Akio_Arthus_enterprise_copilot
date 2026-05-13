"""Build advisor cockpit cards for Akio."""
from __future__ import annotations

from typing import Any

from src.integrations.akio.models import AkioAdvisorCard


def _first_text(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        return "; ".join(str(v) for v in value[:5])
    return fallback


def build_advisor_cards_from_decision(decision: dict[str, Any]) -> list[AkioAdvisorCard]:
    """Create the five enterprise cards expected by the Akio advisor cockpit."""
    advisor_context = decision.get("advisor_context") if isinstance(decision.get("advisor_context"), dict) else {}
    classification = advisor_context.get("classification") if isinstance(advisor_context.get("classification"), dict) else {}
    sentiment = advisor_context.get("sentiment") if isinstance(advisor_context.get("sentiment"), dict) else {}
    lookup_plan = advisor_context.get("arthus_lookup_plan") if isinstance(advisor_context.get("arthus_lookup_plan"), dict) else {}
    customer = decision.get("customer_response_control") if isinstance(decision.get("customer_response_control"), dict) else {}
    action_plan = decision.get("advisor_action_plan") if isinstance(decision.get("advisor_action_plan"), dict) else {}

    route = classification.get("route") or "general"
    intent = classification.get("intent") or "general_question"
    risk_flags = classification.get("risk_flags") if isinstance(classification.get("risk_flags"), list) else []
    operations = lookup_plan.get("operations") if isinstance(lookup_plan.get("operations"), list) else []
    blockers = customer.get("blocked_reasons") if isinstance(customer.get("blocked_reasons"), list) else []

    summary = f"Interaction {route}/{intent}. Risques détectés: {', '.join(risk_flags) if risk_flags else 'aucun risque majeur détecté'}."
    urgency = str(sentiment.get("urgency") or "normal")
    sentiment_label = str(sentiment.get("label") or "neutral")
    severity = "critical" if urgency == "critical" else "high" if urgency == "high" else "medium" if blockers else "info"

    next_actions = action_plan.get("verification_steps") if isinstance(action_plan.get("verification_steps"), list) else []
    if not next_actions and operations:
        next_actions = [f"Vérifier Arthus: {op.get('object_type')}" for op in operations if isinstance(op, dict)]
    if not next_actions:
        next_actions = ["Répondre uniquement avec une information générale sourcée."]

    response = str(customer.get("response") or "Aucun brouillon disponible.")
    allowed = bool(customer.get("allowed_for_customer_send"))

    guardrail_text = "Aucun blocage client détecté. Relecture conseiller recommandée."
    if blockers:
        guardrail_text = "Ne pas envoyer au client tant que ces blockers existent : " + ", ".join(blockers)
    elif operations and not advisor_context.get("arthus_facts"):
        guardrail_text = "Vérification Arthus recommandée avant réponse personnalisée."

    cards = [
        AkioAdvisorCard(
            type="summary",
            severity="info",
            title="Résumé",
            content=summary,
            actions=["attach_summary"],
            source="sofia",
        ),
        AkioAdvisorCard(
            type="sentiment_urgency",
            severity=severity,  # type: ignore[arg-type]
            title="Sentiment / urgence",
            content=f"Sentiment : {sentiment_label}. Urgence : {urgency}. Risque workflow : {decision.get('audit', {}).get('risk_score', 'n/a')}.",
            actions=["raise_priority"] if urgency in {"high", "critical"} else [],
            source="akio",
        ),
        AkioAdvisorCard(
            type="next_best_action",
            severity="medium" if operations else "info",
            title="Prochaine meilleure action",
            content="\n".join(f"{idx + 1}. {step}" for idx, step in enumerate(next_actions[:6])),
            actions=["verify_arthus"] if operations else [],
            source="sofia",
        ),
        AkioAdvisorCard(
            type="draft_response",
            severity="low" if allowed else "medium",
            title="Réponse conseillée",
            content=response[:1800],
            actions=["copy_response"] + (["send_to_validation"] if not allowed else []),
            source="sofia",
            blocked=not allowed,
        ),
        AkioAdvisorCard(
            type="guardrail",
            severity="high" if blockers else "medium" if operations else "info",
            title="Garde-fou",
            content=guardrail_text,
            actions=["create_human_review_task"] if blockers else [],
            source="human" if blockers else "sofia",
            blocked=bool(blockers),
        ),
    ]
    return cards
