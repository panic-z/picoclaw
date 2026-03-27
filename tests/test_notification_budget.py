"""Tests for NotificationBudget — TDD: tests written before implementation."""

from __future__ import annotations

import threading
import time
from unittest.mock import patch


from picoclaw.adaptive import BudgetConfig, NotificationBudget


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_budget(**kwargs) -> NotificationBudget:
    return NotificationBudget(BudgetConfig(**kwargs))


# ---------------------------------------------------------------------------
# 1. Initial state allows sending
# ---------------------------------------------------------------------------

def test_can_send_initial():
    budget = _make_budget()
    allowed, reason = budget.can_send()
    assert allowed is True
    assert reason == "ok"


# ---------------------------------------------------------------------------
# 2. Daily budget exceeded
# ---------------------------------------------------------------------------

def test_daily_budget_exceeded():
    budget = _make_budget(daily_budget=3, cooldown_seconds=0)
    for i in range(3):
        budget.record_sent()
        # advance time so cooldown doesn't fire between sends
        with patch("picoclaw.adaptive.budget.time.time", return_value=time.time() + (i + 1) * 10):
            pass
    # re-create so we can check without cooldown confusion — use a budget
    # with zero cooldown and send exactly daily_budget times
    budget2 = _make_budget(daily_budget=3, cooldown_seconds=0)
    for _ in range(3):
        budget2.record_sent()
    allowed, reason = budget2.can_send()
    assert allowed is False
    assert reason == "daily_budget_exceeded"


# ---------------------------------------------------------------------------
# 3. Cooldown fires immediately after send
# ---------------------------------------------------------------------------

def test_cooldown():
    budget = _make_budget(cooldown_seconds=1800)
    budget.record_sent()
    allowed, reason = budget.can_send()
    assert allowed is False
    assert reason == "cooldown"


# ---------------------------------------------------------------------------
# 4. Cooldown elapsed allows sending again
# ---------------------------------------------------------------------------

def test_cooldown_elapsed():
    now = 1_000_000.0
    with patch("picoclaw.adaptive.budget.time.time", return_value=now):
        budget = _make_budget(cooldown_seconds=1800)
        budget.record_sent()

    future = now + 1801
    with patch("picoclaw.adaptive.budget.time.time", return_value=future):
        allowed, reason = budget.can_send()
    assert allowed is True
    assert reason == "ok"


# ---------------------------------------------------------------------------
# 5. Category quota exceeded
# ---------------------------------------------------------------------------

def test_category_quota():
    budget = _make_budget(
        cooldown_seconds=0,
        daily_budget=100,
        category_quotas={"news": 2},
    )
    budget.record_sent("news")
    budget.record_sent("news")
    allowed, reason = budget.can_send("news")
    assert allowed is False
    assert reason == "category_quota_exceeded"


# ---------------------------------------------------------------------------
# 6. Ignore penalty reduces effective budget
# ---------------------------------------------------------------------------

def test_ignore_penalty():
    budget = _make_budget(
        daily_budget=10,
        cooldown_seconds=0,
        ignore_penalty_threshold=3,
        ignore_penalty_factor=0.5,
    )
    for _ in range(3):
        budget.record_ignored()

    status = budget.get_status()
    assert status["penalty_active"] is True
    # effective budget = floor(10 * 0.5) = 5
    assert status["daily_remaining"] == 5


# ---------------------------------------------------------------------------
# 7. User response resets ignore counter and clears penalty
# ---------------------------------------------------------------------------

def test_user_response_resets_ignore():
    budget = _make_budget(
        daily_budget=10,
        cooldown_seconds=0,
        ignore_penalty_threshold=3,
        ignore_penalty_factor=0.5,
    )
    for _ in range(3):
        budget.record_ignored()
    assert budget.get_status()["penalty_active"] is True

    budget.record_user_response()
    status = budget.get_status()
    assert status["penalty_active"] is False
    assert status["consecutive_ignores"] == 0
    assert status["daily_remaining"] == 10


# ---------------------------------------------------------------------------
# 8. Midnight reset clears counters
# ---------------------------------------------------------------------------

def test_midnight_reset():
    # Pin time to 23:59:59 on some day
    import datetime

    day1 = datetime.datetime(2024, 1, 1, 23, 59, 59).timestamp()
    day2 = datetime.datetime(2024, 1, 2, 0, 0, 1).timestamp()

    with patch("picoclaw.adaptive.budget.time.time", return_value=day1):
        budget = _make_budget(daily_budget=5, cooldown_seconds=0)
        for _ in range(5):
            budget.record_sent()
        assert budget.get_status()["daily_sent"] == 5

    with patch("picoclaw.adaptive.budget.time.time", return_value=day2):
        status = budget.get_status()
        assert status["daily_sent"] == 0
        assert status["daily_remaining"] == 5


# ---------------------------------------------------------------------------
# 9. get_status contains required keys
# ---------------------------------------------------------------------------

def test_get_status_keys():
    budget = _make_budget()
    status = budget.get_status()
    required = {
        "daily_sent",
        "daily_remaining",
        "cooldown_remaining_seconds",
        "consecutive_ignores",
        "penalty_active",
        "category_counts",
    }
    assert required <= set(status.keys())


# ---------------------------------------------------------------------------
# 10. Thread safety
# ---------------------------------------------------------------------------

def test_thread_safety():
    budget = _make_budget(daily_budget=100, cooldown_seconds=0)
    errors: list[Exception] = []

    def worker():
        try:
            budget.record_sent()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert budget.get_status()["daily_sent"] == 20
