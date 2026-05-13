"""Connector-free Akio webhook orchestration."""
from __future__ import annotations

from typing import Any

from src.domain.enterprise_orchestrator import SofiaAudience, build_sofia_e2e_decision
from src.integrations.akio.commands import build_akio_commands_from_decision
from src.integrations.akio.mapper import map_akio_event_to_canonical, to_legacy_akio_payload


def handle_akio_event(raw_event: dict[str, Any], *, audience: SofiaAudience = SofiaAudience.ADVISOR) -> dict[str, Any]:
    """Normalize an Akio event and build a full Sofia advisor decision.

    This function intentionally ignores caller-provided Arthus facts. Real Arthus
    facts must enter through a trusted server-side adapter, never through the
    Akio/web client payload.
    """
    canonical = map_akio_event_to_canonical(raw_event)
    decision = build_sofia_e2e_decision(
        {"akio_interaction": to_legacy_akio_payload(canonical)},
        audience=audience,
        trust_arthus_facts=False,
    ).to_dict()
    commands = build_akio_commands_from_decision(decision)
    return {
        "canonical_interaction": canonical.model_dump(),
        "decision": decision,
        "akio_commands": [cmd.model_dump() for cmd in commands],
        "connector_mode": "contract_only_no_external_side_effect",
    }
