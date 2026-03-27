# tests/test_heartbeat_triage.py
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT
from picoclaw.events import Event, EventBus, Priority
from picoclaw.proactive.orders import StandingOrder, StandingOrderManager
from picoclaw.scheduling.heartbeat import HeartbeatService


def _make_heartbeat(tmp_path, event_bus=None, standing_order_mgr=None):
    hb_file = tmp_path / "HEARTBEAT.md"
    hb_file.write_text("Check on things.")
    command_queue = CommandQueue()
    gateway = MagicMock()
    config = MagicMock()
    config.provider = "openai"
    config.model = "gpt-4o"
    config.api_key = "test"
    bootstrap_loader = MagicMock()
    bootstrap_loader.load.return_value = {"SOUL.md": "You are helpful.", "MEMORY.md": ""}
    memory_store = MagicMock()
    delivery_queue = MagicMock()

    svc = HeartbeatService(
        command_queue=command_queue,
        gateway=gateway,
        config=config,
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        base_dir=tmp_path,
        interval=60,
        active_hours=(0, 24),
        delivery_queue=delivery_queue,
        event_bus=event_bus,
        standing_order_mgr=standing_order_mgr,
    )
    return svc, command_queue


class TestHeartbeatTriagePrompt:
    def test_triage_prompt_includes_events(self, tmp_path):
        bus = EventBus()
        bus.publish(Event(
            type="market.price_alert",
            source="crypto",
            payload={"symbol": "BTC", "change": 5.2},
            priority=Priority.HIGH,
        ))
        svc, cq = _make_heartbeat(tmp_path, event_bus=bus)

        prompt = svc._build_triage_prompt()
        assert "market.price_alert" in prompt
        assert "BTC" in prompt

    def test_triage_prompt_includes_standing_orders(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("""```yaml
orders:
  - name: morning-briefing
    scope: "Compile weather summary"
    trigger: heartbeat
    approval: none
    escalation: never
```""")
        mgr = StandingOrderManager(orders_file)
        mgr.load()
        svc, cq = _make_heartbeat(tmp_path, standing_order_mgr=mgr)

        prompt = svc._build_triage_prompt()
        assert "morning-briefing" in prompt
        assert "Compile weather summary" in prompt

    def test_triage_prompt_with_no_events_no_orders(self, tmp_path):
        bus = EventBus()
        svc, cq = _make_heartbeat(tmp_path, event_bus=bus)

        prompt = svc._build_triage_prompt()
        assert "No pending events" in prompt

    def test_triage_drains_events_from_bus(self, tmp_path):
        bus = EventBus()
        bus.publish(Event(type="test", source="x", payload={}, priority=Priority.NORMAL))
        bus.publish(Event(type="test2", source="x", payload={}, priority=Priority.LOW))
        svc, cq = _make_heartbeat(tmp_path, event_bus=bus)

        svc._build_triage_prompt()
        # Bus should be drained
        assert len(bus.drain()) == 0


class TestHeartbeatBackwardCompat:
    def test_works_without_event_bus(self, tmp_path):
        """Heartbeat still works if event_bus is None (backward compat)."""
        svc, cq = _make_heartbeat(tmp_path)
        prompt = svc._build_triage_prompt()
        assert "Check on things" in prompt

    def test_works_without_standing_orders(self, tmp_path):
        """Heartbeat still works if standing_order_mgr is None."""
        bus = EventBus()
        svc, cq = _make_heartbeat(tmp_path, event_bus=bus)
        prompt = svc._build_triage_prompt()
        assert "No active standing orders" in prompt
