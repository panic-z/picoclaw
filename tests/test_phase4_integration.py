"""Phase 4 integration tests — ChannelRegistry, RoutingRuleEngine, DeliveryRouter, MessageFormatter."""
from __future__ import annotations

from unittest.mock import MagicMock


from picoclaw.channels.registry import ChannelRegistry
from picoclaw.delivery.rules import RoutingRuleEngine
from picoclaw.delivery.router import DeliveryRouter
from picoclaw.delivery.formatter import get_formatter, CLIFormatter, FeishuFormatter


# ---------------------------------------------------------------------------
# Test 1: ChannelRegistry loads from tmp channels.yaml without crashing
# ---------------------------------------------------------------------------

def test_channel_registry_loads(tmp_path):
    """ChannelRegistry loads from a tmp channels.yaml without crashing."""
    channels_yaml = tmp_path / "channels.yaml"
    channels_yaml.write_text(
        "channels:\n"
        "  feishu:\n"
        "    urgency_ceiling: critical\n",
        encoding="utf-8",
    )

    registry = ChannelRegistry(base_dir=tmp_path)

    # Built-in defaults always present
    assert registry.get("cli") is not None
    assert registry.get("feishu") is not None

    # YAML override applied
    feishu_meta = registry.get("feishu")
    assert feishu_meta.urgency_ceiling == "critical"


# ---------------------------------------------------------------------------
# Test 2: RoutingRuleEngine loads from tmp routing_rules.yaml
# ---------------------------------------------------------------------------

def test_rule_engine_loads(tmp_path):
    """RoutingRuleEngine loads from a tmp routing_rules.yaml without crashing."""
    rules_yaml = tmp_path / "routing_rules.yaml"
    rules_yaml.write_text(
        "rules:\n"
        "  - name: route_feishu\n"
        "    when: 'event.source == feishu'\n"
        "    action: route\n"
        "    channel: feishu\n",
        encoding="utf-8",
    )

    engine = RoutingRuleEngine(rules_yaml)
    rules = engine.rules()

    assert len(rules) == 1
    assert rules[0].name == "route_feishu"
    assert rules[0].action.channel == "feishu"


# ---------------------------------------------------------------------------
# Test 3: DeliveryRouter routes to available channel for HIGH urgency
# ---------------------------------------------------------------------------

def test_delivery_router_routes_with_available_channel(tmp_path):
    """Mock registry marks feishu available; urgency=HIGH → router returns feishu."""
    from picoclaw.events.types import Priority

    registry = ChannelRegistry(base_dir=tmp_path)
    registry.mark_available("feishu", True)

    rule_engine = RoutingRuleEngine()

    pattern_tracker = MagicMock()
    pattern_tracker.get_preferred_channel.return_value = None

    router = DeliveryRouter(
        channel_registry=registry,
        rule_engine=rule_engine,
        pattern_tracker=pattern_tracker,
        default_peer_ids={"feishu": "user_abc"},
    )

    result = router.route(message="Hello!", urgency=Priority.HIGH)

    assert result is not None
    channel, peer_id = result
    assert channel == "feishu"
    assert peer_id == "user_abc"


# ---------------------------------------------------------------------------
# Test 4: get_formatter dispatch returns correct formatter types
# ---------------------------------------------------------------------------

def test_formatter_dispatch():
    """get_formatter('cli') returns CLIFormatter; get_formatter('feishu') returns FeishuFormatter."""
    cli_fmt = get_formatter("cli")
    feishu_fmt = get_formatter("feishu")

    assert isinstance(cli_fmt, CLIFormatter)
    assert isinstance(feishu_fmt, FeishuFormatter)

    # Verify they produce output without crashing
    cli_output = cli_fmt.format("Test message", urgency="high")
    assert "Test message" in cli_output

    feishu_output = feishu_fmt.format("Test message", urgency="normal")
    assert isinstance(feishu_output, dict)
    assert "card" in feishu_output


# ---------------------------------------------------------------------------
# Test 5: ChannelRegistry.mark_available / is_available round-trip
# ---------------------------------------------------------------------------

def test_channel_registry_mark_available(tmp_path):
    """mark_available then is_available returns True; mark False returns False."""
    registry = ChannelRegistry(base_dir=tmp_path)

    # Initially not available
    assert registry.is_available("feishu") is False

    # Mark available
    registry.mark_available("feishu", True)
    assert registry.is_available("feishu") is True

    # Mark unavailable
    registry.mark_available("feishu", False)
    assert registry.is_available("feishu") is False
