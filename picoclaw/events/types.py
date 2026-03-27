from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import IntEnum


class Priority(IntEnum):
    """Event priority. Lower value = higher priority."""

    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3

    def is_immediate(self) -> bool:
        return self <= Priority.HIGH


@dataclass
class Event:
    """A single event from a monitor, webhook, or internal source."""

    type: str
    source: str
    payload: dict
    priority: Priority = Priority.NORMAL
    timestamp: float = field(default_factory=time.time)
