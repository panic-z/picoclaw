from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class MonitorState:
    """Runtime state for a single monitor."""
    name: str
    interval: int = 60
    enabled: bool = True
    error_count: int = 0
    last_poll_at: float = 0.0
    disabled_reason: str | None = None

    def should_poll(self) -> bool:
        if not self.enabled:
            return False
        return (time.time() - self.last_poll_at) >= self.interval


class FeedMonitor(ABC):
    """Abstract base for all feed monitors."""

    name: str = "unnamed"
    interval: int = 60

    def __init__(self, config: dict) -> None:
        self._config = config

    @abstractmethod
    def poll(self) -> list:
        """Check source, return new events since last poll."""

    def setup(self) -> None:
        """Optional one-time initialization."""

    def teardown(self) -> None:
        """Optional cleanup."""
