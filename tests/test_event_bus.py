import time
import pytest
from picoclaw.events.types import Event, Priority
from picoclaw.events.bus import EventBus


class TestPriority:
    def test_ordering(self):
        assert Priority.CRITICAL.value < Priority.HIGH.value
        assert Priority.HIGH.value < Priority.NORMAL.value
        assert Priority.NORMAL.value < Priority.LOW.value

    def test_is_immediate(self):
        assert Priority.CRITICAL.is_immediate() is True
        assert Priority.HIGH.is_immediate() is True
        assert Priority.NORMAL.is_immediate() is False
        assert Priority.LOW.is_immediate() is False


class TestEvent:
    def test_create_event(self):
        ev = Event(
            type="market.price_alert",
            source="crypto_monitor",
            payload={"symbol": "BTC_USDT", "change": 5.2},
            priority=Priority.HIGH,
        )
        assert ev.type == "market.price_alert"
        assert ev.source == "crypto_monitor"
        assert ev.payload["symbol"] == "BTC_USDT"
        assert ev.priority == Priority.HIGH
        assert ev.timestamp > 0

    def test_default_timestamp(self):
        before = time.time()
        ev = Event(type="test", source="test", payload={})
        after = time.time()
        assert before <= ev.timestamp <= after

    def test_default_priority_is_normal(self):
        ev = Event(type="test", source="test", payload={})
        assert ev.priority == Priority.NORMAL


class TestEventBusPublishAndDrain:
    def test_publish_and_drain(self):
        bus = EventBus()
        ev = Event(type="test.ping", source="unit", payload={"n": 1})
        bus.publish(ev)
        drained = bus.drain()
        assert len(drained) == 1
        assert drained[0].type == "test.ping"

    def test_drain_clears_queue(self):
        bus = EventBus()
        bus.publish(Event(type="a", source="x", payload={}))
        bus.publish(Event(type="b", source="x", payload={}))
        first = bus.drain()
        assert len(first) == 2
        second = bus.drain()
        assert len(second) == 0

    def test_drain_respects_max_age(self):
        bus = EventBus()
        old = Event(type="old", source="x", payload={}, timestamp=time.time() - 7200)
        new = Event(type="new", source="x", payload={}, timestamp=time.time())
        bus.publish(old)
        bus.publish(new)
        drained = bus.drain(max_age_seconds=3600)
        assert len(drained) == 1
        assert drained[0].type == "new"

    def test_drain_returns_sorted_by_priority_then_time(self):
        bus = EventBus()
        bus.publish(Event(type="low", source="x", payload={}, priority=Priority.LOW))
        bus.publish(Event(type="crit", source="x", payload={}, priority=Priority.CRITICAL))
        bus.publish(Event(type="norm", source="x", payload={}, priority=Priority.NORMAL))
        drained = bus.drain()
        assert [e.type for e in drained] == ["crit", "norm", "low"]


class TestEventBusSubscribe:
    def test_immediate_callback_fires_on_publish(self):
        bus = EventBus()
        received = []
        bus.subscribe("alert.fire", lambda ev: received.append(ev), immediate=True)
        ev = Event(type="alert.fire", source="test", payload={})
        bus.publish(ev)
        assert len(received) == 1
        assert received[0] is ev

    def test_immediate_callback_does_not_fire_for_other_types(self):
        bus = EventBus()
        received = []
        bus.subscribe("alert.fire", lambda ev: received.append(ev), immediate=True)
        bus.publish(Event(type="alert.other", source="test", payload={}))
        assert len(received) == 0

    def test_wildcard_subscribe(self):
        bus = EventBus()
        received = []
        bus.subscribe("alert.*", lambda ev: received.append(ev), immediate=True)
        bus.publish(Event(type="alert.fire", source="test", payload={}))
        bus.publish(Event(type="alert.smoke", source="test", payload={}))
        bus.publish(Event(type="market.up", source="test", payload={}))
        assert len(received) == 2

    def test_unsubscribe(self):
        bus = EventBus()
        received = []
        cb = lambda ev: received.append(ev)
        bus.subscribe("test", cb, immediate=True)
        bus.publish(Event(type="test", source="x", payload={}))
        assert len(received) == 1
        bus.unsubscribe("test", cb)
        bus.publish(Event(type="test", source="x", payload={}))
        assert len(received) == 1

    def test_immediate_events_still_queued_for_drain(self):
        bus = EventBus()
        bus.subscribe("test", lambda ev: None, immediate=True)
        bus.publish(Event(type="test", source="x", payload={}))
        drained = bus.drain()
        assert len(drained) == 1


class TestEventBusThreadSafety:
    def test_concurrent_publish_and_drain(self):
        import threading

        bus = EventBus()
        errors = []

        def publisher(n):
            try:
                for i in range(100):
                    bus.publish(Event(type=f"t{n}", source="thread", payload={"i": i}))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=publisher, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        drained = bus.drain()
        assert len(drained) == 400
