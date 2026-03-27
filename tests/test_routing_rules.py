"""Tests for RoutingRuleEngine condition evaluator and YAML loader."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path


from picoclaw.delivery.rules import RoutingAction, RoutingRule, RoutingRuleEngine


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ctx(
    hour: int = 12,
    minute: int = 0,
    weekday: int = 0,  # 0=Monday … 6=Sunday
    event_type: str = "rss.new_item",
    event_source: str = "rss",
    event_priority: str = "normal",
) -> dict:
    dt = datetime(2024, 1, 1 + weekday, hour, minute)  # 2024-01-01 is Monday
    return {
        "time": dt,
        "event": {
            "type": event_type,
            "source": event_source,
            "priority": event_priority,
        },
    }


def _rule(condition: str) -> RoutingRule:
    return RoutingRule(
        name="test",
        condition=condition,
        action=RoutingAction(action="route", channel="feishu"),
    )


# ---------------------------------------------------------------------------
# 1. time between — normal range
# ---------------------------------------------------------------------------

def test_time_between_normal():
    r = _rule("time between 09:00 and 18:00")
    assert r.matches(_ctx(hour=14)) is True


def test_time_between_outside():
    r = _rule("time between 09:00 and 18:00")
    assert r.matches(_ctx(hour=20)) is False


# ---------------------------------------------------------------------------
# 3. time between — midnight wrap-around
# ---------------------------------------------------------------------------

def test_time_between_midnight_wrap():
    r = _rule("time between 23:00 and 07:00")
    assert r.matches(_ctx(hour=1)) is True
    assert r.matches(_ctx(hour=23, minute=30)) is True
    assert r.matches(_ctx(hour=8)) is False


# ---------------------------------------------------------------------------
# 4 & 5. day in
# ---------------------------------------------------------------------------

def test_day_in():
    r = _rule("day in [mon, tue, wed]")
    assert r.matches(_ctx(weekday=0)) is True   # Monday
    assert r.matches(_ctx(weekday=2)) is True   # Wednesday


def test_day_not_in():
    r = _rule("day in [mon, tue, wed, thu, fri]")
    assert r.matches(_ctx(weekday=5)) is False  # Saturday
    assert r.matches(_ctx(weekday=6)) is False  # Sunday


# ---------------------------------------------------------------------------
# 6. event.source in
# ---------------------------------------------------------------------------

def test_event_source_in():
    r = _rule("event.source in [github, git_local]")
    assert r.matches(_ctx(event_source="github")) is True
    assert r.matches(_ctx(event_source="rss")) is False


# ---------------------------------------------------------------------------
# 7. event.type ==
# ---------------------------------------------------------------------------

def test_event_type_eq():
    r = _rule("event.type == market.price_alert")
    assert r.matches(_ctx(event_type="market.price_alert")) is True
    assert r.matches(_ctx(event_type="rss.new_item")) is False


# ---------------------------------------------------------------------------
# 8. event.priority in
# ---------------------------------------------------------------------------

def test_event_priority_in():
    r = _rule("event.priority in [critical, high]")
    assert r.matches(_ctx(event_priority="critical")) is True
    assert r.matches(_ctx(event_priority="high")) is True
    assert r.matches(_ctx(event_priority="normal")) is False


# ---------------------------------------------------------------------------
# 9 & 10. and
# ---------------------------------------------------------------------------

def test_and_both_true():
    r = _rule("time between 09:00 and 18:00 and day in [mon, tue, wed, thu, fri]")
    assert r.matches(_ctx(hour=10, weekday=0)) is True


def test_and_one_false():
    r = _rule("time between 09:00 and 18:00 and day in [mon, tue, wed, thu, fri]")
    assert r.matches(_ctx(hour=10, weekday=5)) is False  # Saturday


# ---------------------------------------------------------------------------
# 11. or
# ---------------------------------------------------------------------------

def test_or_one_true():
    r = _rule("event.source in [github] or event.source in [gitlab]")
    assert r.matches(_ctx(event_source="gitlab")) is True
    assert r.matches(_ctx(event_source="rss")) is False


# ---------------------------------------------------------------------------
# 12. not
# ---------------------------------------------------------------------------

def test_not():
    r = _rule("not time between 09:00 and 18:00")
    assert r.matches(_ctx(hour=20)) is True
    assert r.matches(_ctx(hour=12)) is False


# ---------------------------------------------------------------------------
# 13 & 14. RoutingRuleEngine.evaluate
# ---------------------------------------------------------------------------

def test_evaluate_first_match():
    engine = RoutingRuleEngine()
    engine._rules = [
        RoutingRule("r1", "event.type == foo", RoutingAction(action="route", channel="ch1")),
        RoutingRule("r2", "event.type == foo", RoutingAction(action="route", channel="ch2")),
    ]
    ctx = _ctx(event_type="foo")
    result = engine.evaluate(ctx)
    assert result is not None
    assert result.channel == "ch1"


def test_evaluate_no_match():
    engine = RoutingRuleEngine()
    engine._rules = [
        RoutingRule("r1", "event.type == foo", RoutingAction(action="route", channel="ch1")),
    ]
    ctx = _ctx(event_type="bar")
    assert engine.evaluate(ctx) is None


# ---------------------------------------------------------------------------
# 15. load actual yaml file
# ---------------------------------------------------------------------------

SAMPLE_YAML = """\
rules:
  - name: quiet-hours
    when: "time between 23:00 and 07:00"
    action: hold
    except: [critical]

  - name: work-hours-feishu
    when: "time between 09:00 and 18:00"
    channel: feishu

  - name: code-to-cli
    when: "event.source in [github, git_local]"
    channel: cli
    fallback: feishu

  - name: market-alerts
    when: "event.type == market.price_alert"
    channel: telegram
"""


def test_load_yaml(tmp_path: Path):
    p = tmp_path / "routing_rules.yaml"
    p.write_text(SAMPLE_YAML)
    engine = RoutingRuleEngine(rules_path=p)
    names = [r.name for r in engine.rules()]
    assert names == ["quiet-hours", "work-hours-feishu", "code-to-cli", "market-alerts"]


# ---------------------------------------------------------------------------
# 16. missing yaml → no crash
# ---------------------------------------------------------------------------

def test_missing_yaml_ok(tmp_path: Path):
    engine = RoutingRuleEngine(rules_path=tmp_path / "nonexistent.yaml")
    assert engine.rules() == []
    assert engine.evaluate(_ctx()) is None


# ---------------------------------------------------------------------------
# 17. hold action with except
# ---------------------------------------------------------------------------

def test_hold_action_except(tmp_path: Path):
    p = tmp_path / "routing_rules.yaml"
    p.write_text(SAMPLE_YAML)
    engine = RoutingRuleEngine(rules_path=p)
    hold_rule = engine.rules()[0]
    assert hold_rule.action.action == "hold"
    assert hold_rule.action.except_urgencies == ["critical"]


# ---------------------------------------------------------------------------
# 18. load yaml with day in condition — must not crash on startup validation
# ---------------------------------------------------------------------------

DAY_IN_YAML = """\
rules:
  - name: weekdays-only
    when: "day in [mon, fri]"
    channel: feishu
"""


def test_load_yaml_with_day_in_does_not_crash(tmp_path: Path):
    p = tmp_path / "routing_rules.yaml"
    p.write_text(DAY_IN_YAML)
    engine = RoutingRuleEngine(rules_path=p)
    names = [r.name for r in engine.rules()]
    assert names == ["weekdays-only"]
