# tests/test_standing_orders.py
import pytest
from picoclaw.proactive.orders import StandingOrder, StandingOrderManager


class TestStandingOrder:
    def test_parse_heartbeat_trigger(self):
        order = StandingOrder(
            name="morning-briefing",
            scope="Compile weather and calendar summary",
            trigger="heartbeat",
            approval="none",
            escalation="never",
        )
        assert order.trigger_kind == "heartbeat"
        assert order.trigger_arg is None

    def test_parse_event_trigger(self):
        order = StandingOrder(
            name="ci-alert",
            scope="Alert on CI failure",
            trigger="event(github.ci_failed)",
            approval="none",
            escalation="immediate",
        )
        assert order.trigger_kind == "event"
        assert order.trigger_arg == "github.ci_failed"

    def test_parse_cron_trigger(self):
        order = StandingOrder(
            name="weekly-report",
            scope="Draft weekly summary",
            trigger="cron(0 17 * * 5)",
            approval="confirm",
            escalation="never",
        )
        assert order.trigger_kind == "cron"
        assert order.trigger_arg == "0 17 * * 5"

    def test_invalid_approval_raises(self):
        with pytest.raises(ValueError, match="approval"):
            StandingOrder(
                name="bad",
                scope="test",
                trigger="heartbeat",
                approval="invalid",
                escalation="never",
            )

    def test_invalid_escalation_raises(self):
        with pytest.raises(ValueError, match="escalation"):
            StandingOrder(
                name="bad",
                scope="test",
                trigger="heartbeat",
                approval="none",
                escalation="invalid",
            )


class TestStandingOrderManagerLoad:
    def test_load_from_file(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text(
            """```yaml
orders:
  - name: morning-briefing
    scope: "Compile weather and calendar summary"
    trigger: heartbeat
    approval: none
    escalation: never
  - name: ci-alert
    scope: "Alert on CI failure"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
```"""
        )
        mgr = StandingOrderManager(orders_file)
        mgr.load()
        assert len(mgr.orders) == 2
        assert mgr.orders[0].name == "morning-briefing"
        assert mgr.orders[1].trigger_kind == "event"

    def test_load_empty_file(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("")
        mgr = StandingOrderManager(orders_file)
        mgr.load()
        assert len(mgr.orders) == 0

    def test_load_missing_file(self, tmp_path):
        mgr = StandingOrderManager(tmp_path / "STANDING_ORDERS.md")
        mgr.load()
        assert len(mgr.orders) == 0

    def test_get_heartbeat_orders(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text(
            """```yaml
orders:
  - name: a
    scope: "do A"
    trigger: heartbeat
    approval: none
    escalation: never
  - name: b
    scope: "do B"
    trigger: "event(test.event)"
    approval: none
    escalation: never
  - name: c
    scope: "do C"
    trigger: heartbeat
    approval: confirm
    escalation: on_error
```"""
        )
        mgr = StandingOrderManager(orders_file)
        mgr.load()
        hb_orders = mgr.get_heartbeat_orders()
        assert len(hb_orders) == 2
        assert [o.name for o in hb_orders] == ["a", "c"]

    def test_get_event_orders(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text(
            """```yaml
orders:
  - name: a
    scope: "do A"
    trigger: heartbeat
    approval: none
    escalation: never
  - name: b
    scope: "do B"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
```"""
        )
        mgr = StandingOrderManager(orders_file)
        mgr.load()
        event_orders = mgr.get_event_orders()
        assert len(event_orders) == 1
        assert event_orders[0].trigger_arg == "github.ci_failed"


from picoclaw.events import Event, EventBus, Priority


class TestStandingOrderManagerWiring:
    def test_wire_event_orders_to_bus(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("""```yaml
orders:
  - name: ci-alert
    scope: "Alert on CI failure"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
```""")
        mgr = StandingOrderManager(orders_file)
        mgr.load()

        bus = EventBus()
        triggered = []
        mgr.wire_event_orders(bus, callback=lambda order, event: triggered.append((order.name, event.type)))

        bus.publish(Event(type="github.ci_failed", source="test", payload={}, priority=Priority.HIGH))
        assert len(triggered) == 1
        assert triggered[0] == ("ci-alert", "github.ci_failed")

    def test_wire_ignores_non_matching_events(self, tmp_path):
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("""```yaml
orders:
  - name: ci-alert
    scope: "Alert on CI failure"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
```""")
        mgr = StandingOrderManager(orders_file)
        mgr.load()

        bus = EventBus()
        triggered = []
        mgr.wire_event_orders(bus, callback=lambda order, event: triggered.append(order.name))

        bus.publish(Event(type="github.pr_merged", source="test", payload={}))
        assert len(triggered) == 0

    def test_wire_immediate_for_escalation_immediate(self, tmp_path):
        """Orders with escalation=immediate should use immediate callbacks."""
        orders_file = tmp_path / "STANDING_ORDERS.md"
        orders_file.write_text("""```yaml
orders:
  - name: ci-alert
    scope: "Alert on CI failure"
    trigger: "event(github.ci_failed)"
    approval: none
    escalation: immediate
  - name: log-alert
    scope: "Log events"
    trigger: "event(github.push)"
    approval: none
    escalation: never
```""")
        mgr = StandingOrderManager(orders_file)
        mgr.load()

        bus = EventBus()
        triggered_immediate = []
        triggered_batch = []

        def cb(order, event):
            if order.escalation == "immediate":
                triggered_immediate.append(order.name)
            else:
                triggered_batch.append(order.name)

        mgr.wire_event_orders(bus, callback=cb)

        bus.publish(Event(type="github.ci_failed", source="test", payload={}))
        bus.publish(Event(type="github.push", source="test", payload={}))

        # Both fire immediately from the callback perspective,
        # but the order's escalation field tells the callback how to handle it
        assert "ci-alert" in triggered_immediate
        assert "log-alert" in triggered_batch
