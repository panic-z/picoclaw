import pytest
from unittest.mock import patch

from picoclaw.monitors.builtin.calendar import CalendarMonitor


class TestCalendarMonitor:
    def test_init(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15, "interval": 60})
        assert m.name == "calendar"
        assert m.interval == 60

    def test_poll_returns_upcoming_event(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15})
        icalbuddy_output = (
            "Team Standup\n"
            " 09:00 - 09:30 | location: Zoom\n"
            " attendees: Alice, Bob\n"
        )
        with patch.object(m, "_run_icalbuddy", return_value=icalbuddy_output):
            with patch.object(m, "_already_alerted", return_value=False):
                events = m.poll()
        assert len(events) >= 1
        assert events[0].type == "calendar.upcoming"
        assert "Team Standup" in events[0].payload["event_title"]

    def test_poll_deduplicates_alerted_events(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15})
        icalbuddy_output = "Daily Sync\n 10:00 - 10:30\n"
        with patch.object(m, "_run_icalbuddy", return_value=icalbuddy_output):
            with patch.object(m, "_already_alerted", return_value=True):
                events = m.poll()
        assert events == []

    def test_poll_returns_empty_on_no_events(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", return_value=""):
            events = m.poll()
        assert events == []

    def test_poll_handles_icalbuddy_not_installed(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", side_effect=FileNotFoundError("icalbuddy not found")):
            events = m.poll()
        assert events == []

    def test_poll_handles_parse_error(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", side_effect=Exception("subprocess error")):
            events = m.poll()
        assert events == []
