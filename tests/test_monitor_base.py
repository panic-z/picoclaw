import time
import threading
import pytest
from unittest.mock import MagicMock, patch

from picoclaw.events import Event, EventBus, Priority
from picoclaw.monitors.base import FeedMonitor, MonitorState
from picoclaw.monitors.runner import MonitorRunner


class DummyMonitor(FeedMonitor):
    name = "dummy"
    interval = 1

    def __init__(self):
        super().__init__(config={})
        self.poll_count = 0
        self.events_to_return = []

    def poll(self) -> list:
        self.poll_count += 1
        return list(self.events_to_return)


class TestMonitorState:
    def test_initial_state(self):
        state = MonitorState(name="test")
        assert state.name == "test"
        assert state.enabled is True
        assert state.error_count == 0
        assert state.last_poll_at == 0.0
        assert state.disabled_reason is None

    def test_should_poll_when_interval_elapsed(self):
        state = MonitorState(name="test", interval=10)
        state.last_poll_at = time.time() - 15
        assert state.should_poll() is True

    def test_should_not_poll_when_interval_not_elapsed(self):
        state = MonitorState(name="test", interval=60)
        state.last_poll_at = time.time() - 10
        assert state.should_poll() is False

    def test_should_not_poll_when_disabled(self):
        state = MonitorState(name="test", interval=1)
        state.enabled = False
        state.last_poll_at = 0
        assert state.should_poll() is False


class TestFeedMonitor:
    def test_abstract_requires_poll(self):
        with pytest.raises(TypeError):
            FeedMonitor(config={})

    def test_concrete_poll_called(self):
        m = DummyMonitor()
        events = m.poll()
        assert m.poll_count == 1

    def test_setup_teardown_noop(self):
        m = DummyMonitor()
        m.setup()
        m.teardown()


class TestMonitorRunner:
    def test_register_and_status(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        m = DummyMonitor()
        runner.register(m)
        status = runner.status()
        assert "dummy" in status

    def test_stop_before_start_is_safe(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        runner.stop()

    def test_publishes_events_to_bus(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        m = DummyMonitor()
        m.events_to_return = [Event(type="test.event", source="dummy", payload={})]
        runner.register(m)
        runner._poll_monitor(m)
        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "test.event"

    def test_error_increments_error_count(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        runner._poll_monitor(m)
        assert runner._states["failing"].error_count == 1

    def test_disables_after_ten_failures(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        for _ in range(10):
            runner._poll_monitor(m)
        state = runner._states["failing"]
        assert state.enabled is False
        assert state.disabled_reason is not None

    def test_disable_emits_event(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        for _ in range(10):
            runner._poll_monitor(m)
        events = bus.drain()
        types = [e.type for e in events]
        assert "monitor.disabled" in types
