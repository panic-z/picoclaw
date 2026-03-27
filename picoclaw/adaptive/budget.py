"""
picoclaw.adaptive.budget — rate limiter for proactive (push) notifications.

Prevents notification fatigue by enforcing:
- A per-day global send budget
- A per-send cooldown window
- Per-category quotas
- An ignore-streak penalty that shrinks the effective daily budget
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field


@dataclass
class BudgetConfig:
    daily_budget: int = 10
    cooldown_seconds: int = 1800
    ignore_penalty_threshold: int = 3
    ignore_penalty_factor: float = 0.5
    category_quotas: dict[str, int] = field(
        default_factory=lambda: {"market": 3, "weather": 2, "code": 5}
    )


class NotificationBudget:
    """In-memory rate limiter for proactive messages. Resets at midnight. Thread-safe."""

    def __init__(self, config: BudgetConfig | None = None) -> None:
        self._config = config or BudgetConfig()
        self._lock = threading.Lock()

        self._daily_sent: int = 0
        self._category_counts: dict[str, int] = {}
        self._last_sent_at: float = 0.0

        self._consecutive_ignores: int = 0
        self._penalty_active: bool = False

        # calendar date (as integer ordinal) of the last reset
        self._last_reset_day: int = self._today_ordinal()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def can_send(self, category: str = "general") -> tuple[bool, str]:
        """Return (allowed, reason) after checking all rate-limit conditions.

        Advisory only: the check and the subsequent record_sent() call are not
        atomic. Callers should treat this as a best-effort gate; the architecture
        intentionally separates the check from the reservation.
        """
        with self._lock:
            self._maybe_reset()
            effective_budget = self._effective_budget()

            if self._daily_sent >= effective_budget:
                return False, "daily_budget_exceeded"

            now = time.time()
            if self._last_sent_at > 0 and (now - self._last_sent_at) < self._config.cooldown_seconds:
                return False, "cooldown"

            quota = self._config.category_quotas.get(category)
            if quota is not None:
                sent_in_cat = self._category_counts.get(category, 0)
                if sent_in_cat >= quota:
                    return False, "category_quota_exceeded"

            return True, "ok"

    def record_sent(self, category: str = "general") -> None:
        """Record that a proactive message was sent."""
        with self._lock:
            self._maybe_reset()
            self._daily_sent += 1
            self._category_counts[category] = self._category_counts.get(category, 0) + 1
            self._last_sent_at = time.time()

    def record_user_response(self) -> None:
        """User responded — reset ignore counter and lift any active penalty."""
        with self._lock:
            self._consecutive_ignores = 0
            self._penalty_active = False

    def record_ignored(self) -> None:
        """Increment ignore streak; activate penalty when threshold is reached."""
        with self._lock:
            self._consecutive_ignores += 1
            if self._consecutive_ignores >= self._config.ignore_penalty_threshold:
                self._penalty_active = True

    def get_status(self) -> dict:
        """Return current state dict suitable for injection into a heartbeat prompt."""
        with self._lock:
            self._maybe_reset()
            effective_budget = self._effective_budget()
            now = time.time()
            if self._last_sent_at > 0:
                elapsed = now - self._last_sent_at
                cooldown_remaining = max(0.0, self._config.cooldown_seconds - elapsed)
            else:
                cooldown_remaining = 0.0

            return {
                "daily_sent": self._daily_sent,
                "daily_remaining": max(0, effective_budget - self._daily_sent),
                "cooldown_remaining_seconds": int(cooldown_remaining),
                "consecutive_ignores": self._consecutive_ignores,
                "penalty_active": self._penalty_active,
                "category_counts": dict(self._category_counts),
            }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _effective_budget(self) -> int:
        """Return daily budget, reduced by penalty factor when penalty is active."""
        if self._penalty_active:
            return math.floor(self._config.daily_budget * self._config.ignore_penalty_factor)
        return self._config.daily_budget

    def _maybe_reset(self) -> None:
        """Reset all daily counters if we have crossed midnight since the last reset."""
        today = self._today_ordinal()
        if today != self._last_reset_day:
            self._daily_sent = 0
            self._category_counts = {}
            self._consecutive_ignores = 0
            self._penalty_active = False
            self._last_reset_day = today

    @staticmethod
    def _today_ordinal() -> int:
        """Return an integer that increments once per calendar day (UTC-like, uses local time)."""
        import datetime  # local import to make patching time.time effective

        return datetime.date.fromtimestamp(time.time()).toordinal()
