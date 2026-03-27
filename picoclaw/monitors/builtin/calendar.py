from __future__ import annotations

import hashlib
import logging
import re
import subprocess
from datetime import datetime, timedelta

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)


class CalendarMonitor(FeedMonitor):
    """Polls macOS calendar via icalBuddy CLI for upcoming events."""

    name = "calendar"
    interval = 60

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 60)
        self._lookahead_minutes = config.get("lookahead_minutes", 15)
        self._alerted: set[str] = set()

    def poll(self) -> list[Event]:
        try:
            output = self._run_icalbuddy()
        except FileNotFoundError:
            log.warning("icalbuddy not installed — calendar monitor inactive. brew install ical-buddy")
            return []
        except Exception as exc:
            log.warning("CalendarMonitor error: %s", exc)
            return []

        if not output.strip():
            return []

        events: list[Event] = []
        for item in self._parse_icalbuddy(output):
            key = hashlib.md5(f"{item['title']}{item.get('start_date', '')}{item['start_time']}".encode()).hexdigest()
            if self._already_alerted(key):
                continue
            self._alerted.add(key)
            events.append(Event(
                type="calendar.upcoming",
                source="calendar",
                payload={
                    "event_title": item["title"],
                    "start_time": item["start_time"],
                    "end_time": item.get("end_time", ""),
                    "location": item.get("location", ""),
                    "attendees": item.get("attendees", ""),
                },
                priority=Priority.NORMAL,
            ))
        return events

    def _already_alerted(self, key: str) -> bool:
        return key in self._alerted

    def _run_icalbuddy(self) -> str:
        now = datetime.now()
        until = now + timedelta(minutes=self._lookahead_minutes)
        until_str = until.strftime('%Y-%m-%d')  # date only — no space that would split into two args
        result = subprocess.run(
            ["icalBuddy", "-f", "-ea", "eventsFrom:now", f"to:{until_str}"],
            capture_output=True, text=True, timeout=10,
        )
        return result.stdout

    def _parse_icalbuddy(self, output: str) -> list[dict]:
        items = []
        current: dict | None = None
        current_date: str = ""
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            # icalBuddy emits a date header line (no leading whitespace, no bullet)
            # e.g. "Monday, 27. March 2026" — detect by absence of leading space and
            # absence of time-separator characters that normal event lines have.
            if not line.startswith(" ") and not line.startswith("\t") and not stripped.startswith("•"):
                # Check if it looks like a date header vs an event title.
                # Date headers contain a comma and a digit (day number).
                if re.search(r"\d{1,2}\.\s+\w+\s+\d{4}", stripped):
                    current_date = stripped
                    continue
                if current:
                    items.append(current)
                current = {"title": stripped, "start_time": "", "start_date": current_date}
            elif not line.startswith(" ") and not line.startswith("\t"):
                if current:
                    items.append(current)
                current = {"title": stripped, "start_time": "", "start_date": current_date}
            elif current is not None:
                if "|" in stripped and (":" in stripped or "-" in stripped):
                    time_part = stripped.split("|")[0].strip()
                    if " - " in time_part:
                        parts = time_part.split(" - ")
                        current["start_time"] = parts[0].strip()
                        current["end_time"] = parts[1].strip()
                    else:
                        current["start_time"] = time_part
                if "location:" in stripped.lower():
                    current["location"] = stripped.split(":", 1)[-1].strip()
                if "attendees:" in stripped.lower():
                    current["attendees"] = stripped.split(":", 1)[-1].strip()
        if current:
            items.append(current)
        return items
