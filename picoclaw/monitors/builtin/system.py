from __future__ import annotations

import logging
import re
import subprocess
import sys

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)

_LOW_BATTERY_THRESHOLD = 20


class SystemMonitor(FeedMonitor):
    """Monitors macOS system state: idle time and battery level."""

    name = "system"
    interval = 30

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 30)
        self._idle_threshold_seconds = config.get("idle_threshold_minutes", 15) * 60
        self._was_idle = False
        self._low_battery_alerted = False

    def setup(self) -> None:
        if sys.platform != "darwin":
            raise RuntimeError(
                f"{self.__class__.__name__} requires macOS (sys.platform={sys.platform!r})"
            )

    def poll(self) -> list[Event]:
        events: list[Event] = []
        try:
            idle_seconds = self._get_idle_seconds()
            battery = self._get_battery_level()
        except Exception as exc:
            log.warning("SystemMonitor poll error: %s", exc)
            return []

        is_idle = idle_seconds >= self._idle_threshold_seconds
        if is_idle and not self._was_idle:
            self._was_idle = True
            events.append(Event(
                type="system.idle",
                source="system",
                payload={"idle_seconds": round(idle_seconds)},
                priority=Priority.LOW,
            ))
        elif not is_idle and self._was_idle:
            self._was_idle = False
            events.append(Event(
                type="system.active",
                source="system",
                payload={"idle_seconds": round(idle_seconds)},
                priority=Priority.NORMAL,
            ))

        if battery is not None and battery <= _LOW_BATTERY_THRESHOLD and not self._low_battery_alerted:
            self._low_battery_alerted = True
            events.append(Event(
                type="system.low_battery",
                source="system",
                payload={"battery_level": battery},
                priority=Priority.HIGH,
            ))
        elif battery is not None and battery > _LOW_BATTERY_THRESHOLD:
            self._low_battery_alerted = False

        return events

    def _get_idle_seconds(self) -> float:
        result = subprocess.run(
            ["ioreg", "-c", "IOHIDSystem"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            raise RuntimeError(f"ioreg failed: {result.stderr.strip()}")
        for line in result.stdout.splitlines():
            m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', line)
            if m:
                return int(m.group(1)) / 1_000_000_000
        return 0.0

    def _get_battery_level(self) -> int | None:
        result = subprocess.run(
            ["pmset", "-g", "batt"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pmset failed: {result.stderr.strip()}")
        for line in result.stdout.splitlines():
            m = re.search(r'(\d+)%', line)
            if m:
                return int(m.group(1))
        return None


class FocusMonitor(FeedMonitor):
    """Monitors macOS Focus mode status via osascript."""

    name = "focus"
    interval = 30

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 30)
        self._last_mode: str = "unknown"

    def setup(self) -> None:
        if sys.platform != "darwin":
            raise RuntimeError(
                f"{self.__class__.__name__} requires macOS (sys.platform={sys.platform!r})"
            )

    def poll(self) -> list[Event]:
        try:
            mode = self._get_focus_mode()
        except Exception as exc:
            log.warning("FocusMonitor poll error: %s", exc)
            return []

        if mode == self._last_mode:
            return []

        previous = self._last_mode
        self._last_mode = mode
        return [Event(
            type="system.focus_changed",
            source="focus",
            payload={"mode": mode, "previous_mode": previous},
            priority=Priority.NORMAL,
        )]

    def _get_focus_mode(self) -> str:
        script = 'tell application "System Events" to get name of current focus mode'
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5,
        )
        mode = result.stdout.strip().lower()
        if not mode or result.returncode != 0:
            return "off"
        return mode.replace(" ", "_")
