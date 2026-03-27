"""Tests for DeliveryRouter — 5-step channel selection waterfall."""
from __future__ import annotations

from unittest.mock import MagicMock


from picoclaw.delivery.router import DeliveryRouter
from picoclaw.delivery.rules import RoutingAction
from picoclaw.events.types import Priority


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_registry(available: dict[str, bool], push_capable: list[str] | None = None):
    """Build a MagicMock ChannelRegistry."""
    registry = MagicMock()

    def is_available(name: str) -> bool:
        return available.get(name, False)

    registry.is_available.side_effect = is_available

    # channels_for_urgency returns ChannelMeta-like mocks with a .name attribute
    def channels_for_urgency(urgency: str):
        return [_meta(n) for n in available]

    registry.channels_for_urgency.side_effect = channels_for_urgency

    caps = push_capable or []

    def push_capable_channels():
        return [_meta(n) for n in caps]

    registry.push_capable_channels.side_effect = push_capable_channels
    return registry


def _meta(name: str) -> MagicMock:
    m = MagicMock()
    m.name = name
    return m


def _rule_action(action: str, channel: str | None = None, fallback: str | None = None,
                 except_urgencies: list[str] | None = None) -> RoutingAction:
    return RoutingAction(
        action=action,
        channel=channel,
        fallback=fallback,
        except_urgencies=except_urgencies or [],
    )


def _rule_engine(action: RoutingAction | None) -> MagicMock:
    engine = MagicMock()
    engine.evaluate.return_value = action
    return engine


def _pattern_tracker(preferred: str | None) -> MagicMock:
    tracker = MagicMock()
    tracker.get_preferred_channel.return_value = preferred
    return tracker


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

class TestRouteByRuleExplicit:
    def test_route_by_rule_explicit(self):
        """Rule returns 'route' to 'feishu', feishu is available → ('feishu', peer_id)."""
        registry = _make_registry({"feishu": True, "telegram": True})
        engine = _rule_engine(_rule_action("route", channel="feishu"))
        router = DeliveryRouter(
            channel_registry=registry,
            rule_engine=engine,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "uid_feishu")


class TestHoldAction:
    def test_route_hold_action(self):
        """Rule returns 'hold', urgency normal (not in except) → None."""
        registry = _make_registry({"feishu": True})
        engine = _rule_engine(_rule_action("hold", except_urgencies=["critical"]))
        router = DeliveryRouter(channel_registry=registry, rule_engine=engine)
        result = router.route("hello", Priority.NORMAL)
        assert result is None

    def test_route_hold_bypassed(self):
        """Rule returns 'hold' with except=['critical'], urgency critical → continues waterfall."""
        registry = _make_registry({"feishu": True}, push_capable=["feishu"])
        engine = _rule_engine(_rule_action("hold", except_urgencies=["critical"]))
        router = DeliveryRouter(
            channel_registry=registry,
            rule_engine=engine,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        # urgency CRITICAL bypasses the hold → waterfall picks feishu
        result = router.route("urgent", Priority.CRITICAL)
        # Must return something (not None)
        assert result is not None
        assert result[0] == "feishu"


class TestDropAction:
    def test_route_drop_action(self):
        """Rule returns 'drop' → ('drop', '')."""
        registry = _make_registry({"feishu": True})
        engine = _rule_engine(_rule_action("drop"))
        router = DeliveryRouter(channel_registry=registry, rule_engine=engine)
        result = router.route("hello", Priority.LOW)
        assert result == ("drop", "")


class TestUrgencyFilter:
    def test_urgency_filter(self):
        """No rule matches, urgency='critical' → only channels whose ceiling >= critical."""
        registry = MagicMock()
        # Only feishu can handle critical; cli cannot
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        router = DeliveryRouter(
            channel_registry=registry,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("critical msg", Priority.CRITICAL)
        assert result == ("feishu", "uid_feishu")
        # Confirm channels_for_urgency was called with 'critical'
        registry.channels_for_urgency.assert_called_with("critical")


class TestAvailabilityFilter:
    def test_availability_filter(self):
        """cli not marked available → not chosen; feishu is available and chosen."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("cli"), _meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        router = DeliveryRouter(
            channel_registry=registry,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result is not None
        assert result[0] == "feishu"


class TestPatternPreference:
    def test_pattern_preference(self):
        """PatternTracker prefers 'feishu', feishu available → chosen first."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu"), _meta("telegram")]
        registry.is_available.side_effect = lambda n: n in ("feishu", "telegram")
        registry.push_capable_channels.return_value = [_meta("feishu"), _meta("telegram")]

        tracker = _pattern_tracker("feishu")
        router = DeliveryRouter(
            channel_registry=registry,
            pattern_tracker=tracker,
            default_peer_ids={"feishu": "uid_feishu", "telegram": "uid_tg"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "uid_feishu")


class TestFallbackPushCapable:
    def test_fallback_push_capable(self):
        """No pattern preference, feishu available and push_capable → chosen as fallback."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        tracker = _pattern_tracker(None)
        router = DeliveryRouter(
            channel_registry=registry,
            pattern_tracker=tracker,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "uid_feishu")


class TestDeferWhenNothingAvailable:
    def test_defer_when_nothing_available(self):
        """Nothing available → returns None."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.return_value = False
        registry.push_capable_channels.return_value = []

        router = DeliveryRouter(channel_registry=registry)
        result = router.route("hello", Priority.LOW)
        assert result is None


class TestNoRuleEngine:
    def test_no_rule_engine(self):
        """DeliveryRouter without rule_engine → skips to waterfall step 2 cleanly."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        router = DeliveryRouter(
            channel_registry=registry,
            rule_engine=None,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "uid_feishu")


class TestNoPatternTracker:
    def test_no_pattern_tracker(self):
        """DeliveryRouter without pattern_tracker → skips step 4 cleanly."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        router = DeliveryRouter(
            channel_registry=registry,
            pattern_tracker=None,
            default_peer_ids={"feishu": "uid_feishu"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "uid_feishu")


class TestRuleFallback:
    def test_rule_route_channel_unavailable_uses_fallback(self):
        """Rule channel unavailable → try fallback channel."""
        registry = MagicMock()
        # feishu unavailable, telegram available
        registry.is_available.side_effect = lambda n: n == "telegram"
        registry.channels_for_urgency.return_value = [_meta("telegram")]
        registry.push_capable_channels.return_value = [_meta("telegram")]

        engine = _rule_engine(_rule_action("route", channel="feishu", fallback="telegram"))
        router = DeliveryRouter(
            channel_registry=registry,
            rule_engine=engine,
            default_peer_ids={"telegram": "uid_tg"},
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("telegram", "uid_tg")

    def test_rule_route_both_unavailable_defers(self):
        """Rule channel and fallback both unavailable → defer to waterfall, then None."""
        registry = MagicMock()
        registry.is_available.return_value = False
        registry.channels_for_urgency.return_value = []
        registry.push_capable_channels.return_value = []

        engine = _rule_engine(_rule_action("route", channel="feishu", fallback="telegram"))
        router = DeliveryRouter(channel_registry=registry, rule_engine=engine)
        result = router.route("hello", Priority.NORMAL)
        assert result is None


class TestNoPeerIdPlaceholder:
    def test_no_peer_id_returns_empty_string(self):
        """Channel chosen but not in default_peer_ids → ('channel', '') placeholder."""
        registry = MagicMock()
        registry.channels_for_urgency.return_value = [_meta("feishu")]
        registry.is_available.side_effect = lambda n: n == "feishu"
        registry.push_capable_channels.return_value = [_meta("feishu")]

        router = DeliveryRouter(
            channel_registry=registry,
            default_peer_ids={},  # no feishu entry
        )
        result = router.route("hello", Priority.NORMAL)
        assert result == ("feishu", "")
