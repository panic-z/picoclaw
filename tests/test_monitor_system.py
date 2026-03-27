import sys
import pytest
from unittest.mock import patch, MagicMock

from picoclaw.monitors.builtin.system import SystemMonitor, FocusMonitor


class TestSystemMonitor:
    def test_init(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 15, "interval": 30})
        assert m.name == "system"
        assert m.interval == 30

    def test_setup_raises_on_non_macos(self):
        m = SystemMonitor(config={})
        with patch.object(sys, "platform", "linux"):
            with pytest.raises(RuntimeError, match="requires macOS"):
                m.setup()

    def test_setup_succeeds_on_macos(self):
        m = SystemMonitor(config={})
        with patch.object(sys, "platform", "darwin"):
            m.setup()  # should not raise

    def test_poll_emits_idle_event_when_threshold_exceeded(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 1})
        with patch.object(m, "_get_idle_seconds", return_value=120):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        assert any(e.type == "system.idle" for e in events)

    def test_poll_emits_active_event_on_return_from_idle(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 1})
        m._was_idle = True
        with patch.object(m, "_get_idle_seconds", return_value=5):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        assert any(e.type == "system.active" for e in events)

    def test_poll_emits_low_battery_event(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 60})
        with patch.object(m, "_get_idle_seconds", return_value=0):
            with patch.object(m, "_get_battery_level", return_value=15):
                events = m.poll()
        assert any(e.type == "system.low_battery" for e in events)

    def test_poll_no_events_on_normal_state(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 60})
        m._low_battery_alerted = False
        with patch.object(m, "_get_idle_seconds", return_value=0):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        idle_or_battery = [e for e in events if e.type in ("system.idle", "system.low_battery")]
        assert idle_or_battery == []

    def test_poll_handles_ioreg_error(self):
        m = SystemMonitor(config={})
        with patch.object(m, "_get_idle_seconds", side_effect=Exception("ioreg not found")):
            with patch.object(m, "_get_battery_level", return_value=100):
                events = m.poll()
        assert events == []


class TestFocusMonitor:
    def test_init(self):
        m = FocusMonitor(config={"interval": 30})
        assert m.name == "focus"

    def test_setup_raises_on_non_macos(self):
        m = FocusMonitor(config={})
        with patch.object(sys, "platform", "win32"):
            with pytest.raises(RuntimeError, match="requires macOS"):
                m.setup()

    def test_setup_succeeds_on_macos(self):
        m = FocusMonitor(config={})
        with patch.object(sys, "platform", "darwin"):
            m.setup()  # should not raise

    def test_poll_emits_focus_changed_on_mode_change(self):
        m = FocusMonitor(config={})
        m._last_mode = "off"
        with patch.object(m, "_get_focus_mode", return_value="do_not_disturb"):
            events = m.poll()
        assert len(events) == 1
        assert events[0].type == "system.focus_changed"
        assert events[0].payload["mode"] == "do_not_disturb"
        assert events[0].payload["previous_mode"] == "off"

    def test_poll_no_event_when_mode_unchanged(self):
        m = FocusMonitor(config={})
        m._last_mode = "work"
        with patch.object(m, "_get_focus_mode", return_value="work"):
            events = m.poll()
        assert events == []

    def test_poll_handles_error(self):
        m = FocusMonitor(config={})
        with patch.object(m, "_get_focus_mode", side_effect=Exception("osascript failed")):
            events = m.poll()
        assert events == []
