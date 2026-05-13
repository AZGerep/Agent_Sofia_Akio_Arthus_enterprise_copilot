"""Event bus for decoupled communication."""
import logging
from typing import Dict, List, Callable, Any
from collections import defaultdict

logger = logging.getLogger(__name__)


class EventBus:
    """Event bus for decoupled communication."""

    def __init__(self):
        self._subscribers: Dict[str, List[Callable]] = defaultdict(list)

    def subscribe(self, event: str, callback: Callable):
        self._subscribers[event].append(callback)
        logger.info("Subscribed to event=%s", event)

    def unsubscribe(self, event: str, callback: Callable):
        if callback in self._subscribers[event]:
            self._subscribers[event].remove(callback)

    def publish(self, event: str, data: Any = None):
        for callback in self._subscribers.get(event, []):
            try:
                callback(data)
            except Exception:
                logger.exception("Event callback failed event=%s", event)


# Singleton
_event_bus = None


def get_event_bus() -> EventBus:
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBus()
    return _event_bus