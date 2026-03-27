# tests/test_webhooks.py
import json
import pytest
from unittest.mock import MagicMock, AsyncMock

from picoclaw.events import Event, EventBus, Priority
from picoclaw.webhooks.server import WebhookServer, _parse_priority


class TestParsePriority:
    def test_valid_priorities(self):
        assert _parse_priority("critical") == Priority.CRITICAL
        assert _parse_priority("high") == Priority.HIGH
        assert _parse_priority("normal") == Priority.NORMAL
        assert _parse_priority("low") == Priority.LOW

    def test_case_insensitive(self):
        assert _parse_priority("CRITICAL") == Priority.CRITICAL
        assert _parse_priority("High") == Priority.HIGH

    def test_default_on_invalid(self):
        assert _parse_priority("bogus") == Priority.NORMAL
        assert _parse_priority("") == Priority.NORMAL
        assert _parse_priority(None) == Priority.NORMAL


class TestWebhookServerInit:
    def test_init(self):
        bus = EventBus()
        gateway = MagicMock()
        server = WebhookServer(
            event_bus=bus,
            gateway=gateway,
            secret="test-secret",
            host="127.0.0.1",
            port=18790,
        )
        assert server._host == "127.0.0.1"
        assert server._port == 18790

    def test_auth_check_valid(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret="abc123")
        assert server._check_auth("Bearer abc123") is True

    def test_auth_check_invalid(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret="abc123")
        assert server._check_auth("Bearer wrong") is False
        assert server._check_auth("abc123") is False
        assert server._check_auth("") is False
        assert server._check_auth(None) is False

    def test_no_auth_when_no_secret(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)
        assert server._check_auth(None) is True
        assert server._check_auth("anything") is True


class TestWakeEndpoint:
    def test_wake_publishes_event(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        server._handle_wake({
            "type": "github.ci_failed",
            "payload": {"repo": "picoclaw"},
            "priority": "high",
        })

        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "github.ci_failed"
        assert events[0].source == "webhook"
        assert events[0].payload == {"repo": "picoclaw"}
        assert events[0].priority == Priority.HIGH

    def test_wake_default_priority(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        server._handle_wake({"type": "test", "payload": {}})

        events = bus.drain()
        assert events[0].priority == Priority.NORMAL

    def test_wake_missing_type_raises(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        with pytest.raises(ValueError, match="type"):
            server._handle_wake({"payload": {}})


class TestAgentEndpoint:
    def test_agent_routes_message(self):
        bus = EventBus()
        gateway = MagicMock()
        gateway._router = MagicMock()
        gateway._router.route.return_value = "agent response"
        server = WebhookServer(event_bus=bus, gateway=gateway, secret=None)

        result = server._handle_agent({
            "prompt": "What's the weather?",
            "session": "isolated",
        })

        assert result == "agent response"
        gateway._router.route.assert_called_once()
        call_args = gateway._router.route.call_args[0][0]
        assert call_args.text == "What's the weather?"
        assert call_args.channel == "webhook"

    def test_agent_missing_prompt_raises(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        with pytest.raises(ValueError, match="prompt"):
            server._handle_agent({"session": "main"})
