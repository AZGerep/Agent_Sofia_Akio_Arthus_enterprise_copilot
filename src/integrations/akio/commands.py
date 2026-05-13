"""Akio command factory.

Sofia emits command intents only. A real Akio connector can translate them to
webhooks, API calls, side-panel UI actions or workflow tasks.
"""
from __future__ import annotations

import hashlib
from typing import Any

from src.integrations.akio.advisor_cards import build_advisor_cards_from_decision
from src.integrations.akio.models import AkioAdvisorCard, AkioCommand


def _idempotency(interaction_id: str, command: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(f"{interaction_id}:{command}:{payload}".encode("utf-8")).hexdigest()[:24]
    return f"{interaction_id}:{command}:{digest}"


def command(interaction_id: str, name: str, payload: dict[str, Any], reason: str) -> AkioCommand:
    return AkioCommand(
        command=name,  # type: ignore[arg-type]
        interaction_id=interaction_id,
        payload=payload,
        reason=reason,
        idempotency_key=_idempotency(interaction_id, name, payload),
    )


def display_advisor_cards(interaction_id: str, cards: list[AkioAdvisorCard]) -> AkioCommand:
    return command(
        interaction_id,
        "display_advisor_cards",
        {"cards": [card.model_dump() for card in cards]},
        "Afficher le cockpit Sofia directement dans le poste conseiller Akio.",
    )


def build_akio_commands_from_decision(decision: dict[str, Any]) -> list[AkioCommand]:
    advisor_context = decision.get("advisor_context") if isinstance(decision.get("advisor_context"), dict) else {}
    interaction = advisor_context.get("interaction") if isinstance(advisor_context.get("interaction"), dict) else {}
    interaction_id = str(interaction.get("interaction_id") or decision.get("decision_id") or "unknown")
    classification = advisor_context.get("classification") if isinstance(advisor_context.get("classification"), dict) else {}
    sentiment = advisor_context.get("sentiment") if isinstance(advisor_context.get("sentiment"), dict) else {}
    customer = decision.get("customer_response_control") if isinstance(decision.get("customer_response_control"), dict) else {}
    review = decision.get("human_review") if isinstance(decision.get("human_review"), dict) else {}

    cards = build_advisor_cards_from_decision(decision)
    commands: list[AkioCommand] = [display_advisor_cards(interaction_id, cards)]

    tags = [classification.get("route"), classification.get("intent"), sentiment.get("label")]
    tags = [str(tag) for tag in tags if tag]
    commands.append(command(interaction_id, "tag_interaction", {"tags": tags}, "Classer l'interaction pour routage et reporting."))

    if sentiment.get("urgency") in {"high", "critical"} or review.get("required"):
        commands.append(command(interaction_id, "raise_priority", {"severity": review.get("severity") or sentiment.get("urgency")}, "Risque ou urgence détecté."))

    commands.append(
        command(
            interaction_id,
            "attach_response_draft",
            {
                "allowed_for_customer_send": bool(customer.get("allowed_for_customer_send")),
                "draft_scope": customer.get("draft_scope"),
                "blocked_reasons": customer.get("blocked_reasons") or [],
            },
            "Attacher le brouillon contrôlé à l'interaction Akio.",
        )
    )

    if review.get("required"):
        commands.append(
            command(
                interaction_id,
                "create_human_review_task",
                {
                    "ticket_id": review.get("ticket_id"),
                    "queue": review.get("queue"),
                    "severity": review.get("severity"),
                    "sla_minutes": review.get("sla_minutes"),
                },
                "Validation humaine obligatoire avant réponse client.",
            )
        )
    return commands
