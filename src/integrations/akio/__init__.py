"""Akio integration boundary for Sofia.

The Akio boundary normalizes omnichannel events, builds advisor cards and emits
commands that an Akio connector/side panel can execute later.
"""

from src.integrations.akio.models import (
    AkioAdvisorCard,
    AkioCanonicalInteraction,
    AkioCommand,
    AkioCommandName,
)
from src.integrations.akio.mapper import map_akio_event_to_canonical
from src.integrations.akio.commands import build_akio_commands_from_decision
from src.integrations.akio.advisor_cards import build_advisor_cards_from_decision

__all__ = [
    "AkioAdvisorCard",
    "AkioCanonicalInteraction",
    "AkioCommand",
    "AkioCommandName",
    "map_akio_event_to_canonical",
    "build_akio_commands_from_decision",
    "build_advisor_cards_from_decision",
]
