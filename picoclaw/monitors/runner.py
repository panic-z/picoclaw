from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor, MonitorState

if TYPE_CHECKING:
    from picoclaw.events import EventBus

log = logging.getLogger(__name__)

_MAX_ERRORS = 10


class MonitorRunner:
    """Manages polling threads for all registered monitors."""

    def __init__(self, event_bus: "EventBus") -> None:
        self._bus = event_bus
        self._monitors: list[FeedMonitor] = []
        self._states: dict[str, MonitorState] = {}
        self._threads: list[threading.Thread] = []
        self._shutdown = threading.Event()

    def register(self, monitor: FeedMonitor) -> None:
        if monitor.name in self._states:
            raise ValueError(f"Monitor '{monitor.name}' is already registered")
        self._monitors.append(monitor)
        self._states[monitor.name] = MonitorState(
            name=monitor.name,
            interval=monitor.interval,
        )

    def start(self) -> None:
        self._shutdown.clear()
        for monitor in self._monitors:
            t = threading.Thread(
                target=self._run_monitor,
                args=(monitor,),
                daemon=True,
                name=f"monitor-{monitor.name}",
            )
            t.start()
            self._threads.append(t)
        log.info("MonitorRunner started %d monitors", len(self._monitors))

    def stop(self) -> None:
        self._shutdown.set()
        for t in self._threads:
            t.join(timeout=5)
            if t.is_alive():
                log.warning("Monitor thread %s did not stop within timeout", t.name)
        self._threads.clear()

    def status(self) -> dict:
        return {
            name: {
                "enabled": state.enabled,
                "error_count": state.error_count,
                "last_poll_at": state.last_poll_at,
                "disabled_reason": state.disabled_reason,
            }
            for name, state in self._states.items()
        }

    def _run_monitor(self, monitor: FeedMonitor) -> None:
        try:
            monitor.setup()
        except Exception:
            log.exception("Monitor %s setup failed, disabling", monitor.name)
            state = self._states.get(monitor.name)
            if state:
                state.enabled = False
                state.disabled_reason = "setup failed"
            return  # don't enter polling loop

        while not self._shutdown.is_set():
            state = self._states[monitor.name]
            if not state.enabled:
                break  # monitor was disabled (setup failed or max errors reached), exit thread
            if state.should_poll():
                self._poll_monitor(monitor)
            self._shutdown.wait(timeout=1)

        try:
            monitor.teardown()
        except Exception:
            log.exception("Monitor %s teardown failed", monitor.name)

    def _poll_monitor(self, monitor: FeedMonitor) -> None:
        state = self._states[monitor.name]
        try:
            state.last_poll_at = time.time()  # stamp before poll so interval is wall-clock accurate
            events = monitor.poll()
            state.error_count = 0
            for event in events:
                self._bus.publish(event)
        except Exception as exc:
            state.error_count += 1
            state.last_poll_at = time.time()
            log.warning("Monitor %s poll failed (#%d): %s", monitor.name, state.error_count, exc)
            if state.error_count >= _MAX_ERRORS:
                state.enabled = False
                state.disabled_reason = str(exc)
                log.error("Monitor %s disabled after %d failures", monitor.name, _MAX_ERRORS)
                self._bus.publish(Event(
                    type="monitor.disabled",
                    source="monitor_runner",
                    payload={"monitor": monitor.name, "reason": str(exc)},
                    priority=Priority.HIGH,
                ))
