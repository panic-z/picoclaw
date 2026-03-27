# tests/test_proactive_integration.py
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT
from picoclaw.events import Event, EventBus, Priority
from picoclaw.proactive.orders import StandingOrderManager
from picoclaw.scheduling.heartbeat import HeartbeatService


class TestProactiveIntegration:
    def test_event_flows_through_to_heartbeat_triage(self, tmp_path):
        """End-to-end: event published → bus → heartbeat triage prompt includes it."""
        hb_file = tmp_path / "HEARTBEAT.md"
        hb_file.write_text("Monitor status.")

        bus = EventBus()
        command_queue = CommandQueue()
        config = MagicMock(provider="openai", model="gpt-4o", api_key="test")
        bootstrap_loader = MagicMock()
        bootstrap_loader.load.return_value = {"SOUL.md": "helpful", "MEMORY.md": ""}

        svc = HeartbeatService(
            command_queue=command_queue,
            gateway=MagicMock(),
            config=config,
            bootstrap_loader=bootstrap_loader,
            memory_store=MagicMock(),
            base_dir=tmp_path,
            interval=60,
            active_hours=(0, 24),
            delivery_queue=MagicMock(),
            event_bus=bus,
        )

        bus.publish(Event(
            type="github.ci_failed",
            source="github_monitor",
            payload={"repo": "picoclaw", "branch": "main"},
            priority=Priority.HIGH,
        ))

        prompt = svc._build_triage_prompt()
        assert "github.ci_failed" in prompt
        assert "picoclaw" in prompt
        assert "Monitor status." in prompt

    def test_standing_order_event_trigger_fires(self, tmp_path):
        """End-to-end: standing order with event trigger fires when event published."""
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("""```yaml
orders:
  - name: ci-watcher
    scope: "Alert on CI failure"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
```""")

        bus = EventBus()
        mgr = StandingOrderManager(orders_file)
        mgr.load()

        triggered = []
        mgr.wire_event_orders(bus, callback=lambda o, e: triggered.append(o.name))

        bus.publish(Event(type="github.ci_failed", source="test", payload={}))
        assert triggered == ["ci-watcher"]

        bus.publish(Event(type="github.pr_merged", source="test", payload={}))
        assert triggered == ["ci-watcher"]  # No new trigger

    def test_webhook_event_reaches_heartbeat(self, tmp_path):
        """End-to-end: webhook → event bus → heartbeat triage."""
        from picoclaw.webhooks.server import WebhookServer

        bus = EventBus()
        gateway = MagicMock()
        webhook = WebhookServer(event_bus=bus, gateway=gateway, secret=None)

        webhook._handle_wake({
            "type": "external.alert",
            "payload": {"msg": "server down"},
            "priority": "critical",
        })

        hb_file = tmp_path / "HEARTBEAT.md"
        hb_file.write_text("Check things.")

        svc = HeartbeatService(
            command_queue=CommandQueue(),
            gateway=MagicMock(),
            config=MagicMock(provider="openai", model="gpt-4o", api_key="test"),
            bootstrap_loader=MagicMock(load=MagicMock(return_value={"SOUL.md": "", "MEMORY.md": ""})),
            memory_store=MagicMock(),
            base_dir=tmp_path,
            delivery_queue=MagicMock(),
            event_bus=bus,
        )

        prompt = svc._build_triage_prompt()
        assert "external.alert" in prompt
        assert "CRITICAL" in prompt
        assert "server down" in prompt
