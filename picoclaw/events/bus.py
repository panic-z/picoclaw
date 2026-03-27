from __future__ import annotations

import fnmatch
import logging
import threading
import time
from collections import deque
from typing import Callable

from picoclaw.events.types import Event, Priority

log = logging.getLogger(__name__)


class EventBus:
    """In-process pub/sub with immediate callbacks and batched drain."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: deque[Event] = deque()
        self._subscribers: dict[str, list[tuple[Callable[[Event], None], bool]]] = {}

    def publish(self, event: Event) -> None:
        """Publish an event. Fires immediate callbacks, then queues for drain."""
        with self._lock:
            self._queue.append(event)
            matching = self._get_matching_subscribers(event.type)

        for callback, immediate in matching:
            if immediate:
                try:
                    callback(event)
                except Exception:
                    log.exception("Immediate callback failed for event %s", event.type)

    def subscribe(
        self,
        event_type: str,
        callback: Callable[[Event], None],
        immediate: bool = False,
    ) -> None:
        """Subscribe to an event type. Supports glob patterns (e.g., 'alert.*')."""
        with self._lock:
            self._subscribers.setdefault(event_type, []).append((callback, immediate))

    def unsubscribe(self, event_type: str, callback: Callable[[Event], None]) -> None:
        """Remove a callback for an event type."""
        with self._lock:
            subs = self._subscribers.get(event_type, [])
            self._subscribers[event_type] = [
                (cb, imm) for cb, imm in subs if cb is not callback
            ]

    def drain(self, max_age_seconds: int = 3600) -> list[Event]:
        """Drain all queued events, filtering by age. Returns sorted by priority then time."""
        cutoff = time.time() - max_age_seconds
        with self._lock:
            events = list(self._queue)
            self._queue.clear()

        fresh = [e for e in events if e.timestamp >= cutoff]
        fresh.sort(key=lambda e: (e.priority, e.timestamp))
        return fresh

    def _get_matching_subscribers(
        self, event_type: str
    ) -> list[tuple[Callable[[Event], None], bool]]:
        """Find all subscribers whose pattern matches the event type. Lock must be held."""
        result = []
        for pattern, subs in self._subscribers.items():
            if fnmatch.fnmatch(event_type, pattern):
                result.extend(subs)
        return result
