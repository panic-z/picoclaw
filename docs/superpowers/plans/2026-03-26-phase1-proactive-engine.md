# Phase 1: Proactive Engine — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add standing orders, an event bus, enhanced heartbeat triage, and webhook endpoints to picoclaw — transforming it from a reactive assistant into one that proactively initiates conversations.

**Architecture:** A new `EventBus` (in-process pub/sub) connects event producers to consumers. A `StandingOrderManager` parses `STANDING_ORDERS.md` and wires triggers to the EventBus or CronService. The existing `HeartbeatService` evolves into a triage engine that drains batched events, evaluates standing orders, and decides what to surface. Two new HTTP webhook endpoints allow external systems to push events.

**Tech Stack:** Python 3.11+, threading, dataclasses, aiohttp (webhooks), pytest, existing picoclaw infrastructure.

---

## File Structure

| Action | Path | Responsibility |
|---|---|---|
| Create | `picoclaw/events/__init__.py` | Package init, re-exports |
| Create | `picoclaw/events/types.py` | `Event` dataclass, `Priority` enum |
| Create | `picoclaw/events/bus.py` | `EventBus` class — pub/sub with immediate + batched modes |
| Create | `picoclaw/proactive/__init__.py` | Package init |
| Create | `picoclaw/proactive/orders.py` | `StandingOrderManager` — parse STANDING_ORDERS.md, wire triggers |
| Modify | `picoclaw/scheduling/heartbeat.py` | Enhance with event drain, standing order eval, triage prompt |
| Create | `picoclaw/webhooks/__init__.py` | Package init |
| Create | `picoclaw/webhooks/server.py` | HTTP webhook server with `/hooks/wake` and `/hooks/agent` |
| Modify | `picoclaw/concurrency/queue.py` | Add `LANE_WEBHOOK` constant |
| Modify | `picoclaw/cli/main.py` | Wire new components into startup sequence |
| Create | `tests/test_event_bus.py` | EventBus unit tests |
| Create | `tests/test_standing_orders.py` | StandingOrderManager unit tests |
| Create | `tests/test_heartbeat_triage.py` | Enhanced heartbeat triage tests |
| Create | `tests/test_webhooks.py` | Webhook endpoint tests |
| Create | `tests/test_proactive_integration.py` | End-to-end integration test |

---

## Task 1: Event Types

**Files:**
- Create: `picoclaw/events/__init__.py`
- Create: `picoclaw/events/types.py`
- Test: `tests/test_event_bus.py`

- [ ] **Step 1: Create the events package init**

```python
# picoclaw/events/__init__.py
from picoclaw.events.types import Event, Priority

__all__ = ["Event", "Priority"]
```

- [ ] **Step 2: Write failing tests for Event and Priority**

```python
# tests/test_event_bus.py
import time
import pytest
from picoclaw.events.types import Event, Priority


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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_event_bus.py::TestPriority tests/test_event_bus.py::TestEvent -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.events.types'`

- [ ] **Step 4: Implement Event and Priority**

```python
# picoclaw/events/types.py
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import IntEnum


class Priority(IntEnum):
    """Event priority. Lower value = higher priority."""

    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3

    def is_immediate(self) -> bool:
        return self <= Priority.HIGH


@dataclass
class Event:
    """A single event from a monitor, webhook, or internal source."""

    type: str
    source: str
    payload: dict
    priority: Priority = Priority.NORMAL
    timestamp: float = field(default_factory=time.time)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_event_bus.py::TestPriority tests/test_event_bus.py::TestEvent -v`
Expected: 6 passed

- [ ] **Step 6: Commit**

```bash
git add picoclaw/events/__init__.py picoclaw/events/types.py tests/test_event_bus.py
git commit -m "feat: add Event dataclass and Priority enum for event bus"
```

---

## Task 2: EventBus Core

**Files:**
- Create: `picoclaw/events/bus.py`
- Modify: `picoclaw/events/__init__.py`
- Test: `tests/test_event_bus.py`

- [ ] **Step 1: Write failing tests for EventBus**

Append to `tests/test_event_bus.py`:

```python
from picoclaw.events.bus import EventBus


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_event_bus.py::TestEventBusPublishAndDrain tests/test_event_bus.py::TestEventBusSubscribe tests/test_event_bus.py::TestEventBusThreadSafety -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.events.bus'`

- [ ] **Step 3: Implement EventBus**

```python
# picoclaw/events/bus.py
from __future__ import annotations

import fnmatch
import logging
import threading
import time
from collections import deque
from typing import Callable

from picoclaw.events.types import Event, Priority

log = logging.getLogger(__name__)


class EventBus:
    """In-process pub/sub with immediate callbacks and batched drain."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: deque[Event] = deque()
        # pattern -> list of (callback, immediate)
        self._subscribers: dict[str, list[tuple[Callable[[Event], None], bool]]] = {}

    def publish(self, event: Event) -> None:
        """Publish an event. Fires immediate callbacks, then queues for drain."""
        with self._lock:
            self._queue.append(event)
            matching = self._get_matching_subscribers(event.type)

        # Fire immediate callbacks outside the lock to avoid deadlocks
        for callback, immediate in matching:
            if immediate:
                try:
                    callback(event)
                except Exception:
                    log.exception("Immediate callback failed for event %s", event.type)

    def subscribe(
        self,
        event_type: str,
        callback: Callable[[Event], None],
        immediate: bool = False,
    ) -> None:
        """Subscribe to an event type. Supports glob patterns (e.g., 'alert.*')."""
        with self._lock:
            self._subscribers.setdefault(event_type, []).append((callback, immediate))

    def unsubscribe(self, event_type: str, callback: Callable[[Event], None]) -> None:
        """Remove a callback for an event type."""
        with self._lock:
            subs = self._subscribers.get(event_type, [])
            self._subscribers[event_type] = [
                (cb, imm) for cb, imm in subs if cb is not callback
            ]

    def drain(self, max_age_seconds: int = 3600) -> list[Event]:
        """Drain all queued events, filtering by age. Returns sorted by priority then time."""
        cutoff = time.time() - max_age_seconds
        with self._lock:
            events = list(self._queue)
            self._queue.clear()

        fresh = [e for e in events if e.timestamp >= cutoff]
        fresh.sort(key=lambda e: (e.priority, e.timestamp))
        return fresh

    def _get_matching_subscribers(
        self, event_type: str
    ) -> list[tuple[Callable[[Event], None], bool]]:
        """Find all subscribers whose pattern matches the event type. Lock must be held."""
        result = []
        for pattern, subs in self._subscribers.items():
            if fnmatch.fnmatch(event_type, pattern):
                result.extend(subs)
        return result
```

- [ ] **Step 4: Update events __init__.py**

```python
# picoclaw/events/__init__.py
from picoclaw.events.types import Event, Priority
from picoclaw.events.bus import EventBus

__all__ = ["Event", "EventBus", "Priority"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_event_bus.py -v`
Expected: All 15 tests passed

- [ ] **Step 6: Commit**

```bash
git add picoclaw/events/bus.py picoclaw/events/__init__.py tests/test_event_bus.py
git commit -m "feat: add EventBus with immediate callbacks and batched drain"
```

---

## Task 3: Standing Order Data Model

**Files:**
- Create: `picoclaw/proactive/__init__.py`
- Create: `picoclaw/proactive/orders.py`
- Test: `tests/test_standing_orders.py`

- [ ] **Step 1: Create proactive package init**

```python
# picoclaw/proactive/__init__.py
```

- [ ] **Step 2: Write failing tests for StandingOrder dataclass and parsing**

```python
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_standing_orders.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.proactive.orders'`

- [ ] **Step 4: Implement StandingOrder and StandingOrderManager**

```python
# picoclaw/proactive/orders.py
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

log = logging.getLogger(__name__)

VALID_APPROVALS = {"none", "confirm", "escalate"}
VALID_ESCALATIONS = {"never", "on_error", "immediate"}
_TRIGGER_RE = re.compile(r"^(event|cron)\((.+)\)$")


@dataclass
class StandingOrder:
    """A single standing order defining autonomous agent authority."""

    name: str
    scope: str
    trigger: str
    approval: str
    escalation: str

    def __post_init__(self) -> None:
        if self.approval not in VALID_APPROVALS:
            raise ValueError(
                f"Invalid approval '{self.approval}', must be one of {VALID_APPROVALS}"
            )
        if self.escalation not in VALID_ESCALATIONS:
            raise ValueError(
                f"Invalid escalation '{self.escalation}', must be one of {VALID_ESCALATIONS}"
            )

    @property
    def trigger_kind(self) -> str:
        """Returns 'heartbeat', 'event', or 'cron'."""
        m = _TRIGGER_RE.match(self.trigger)
        if m:
            return m.group(1)
        return "heartbeat"

    @property
    def trigger_arg(self) -> Optional[str]:
        """Returns the argument inside event(...) or cron(...), or None for heartbeat."""
        m = _TRIGGER_RE.match(self.trigger)
        if m:
            return m.group(2)
        return None


class StandingOrderManager:
    """Loads and manages standing orders from STANDING_ORDERS.md."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.orders: list[StandingOrder] = []

    def load(self) -> None:
        """Load standing orders from the YAML code block in STANDING_ORDERS.md."""
        self.orders = []
        if not self._path.exists():
            log.debug("No STANDING_ORDERS.md at %s", self._path)
            return

        content = self._path.read_text().strip()
        if not content:
            return

        # Extract YAML from fenced code block
        yaml_block = self._extract_yaml(content)
        if not yaml_block:
            log.warning("No YAML block found in %s", self._path)
            return

        try:
            data = yaml.safe_load(yaml_block)
        except yaml.YAMLError:
            log.exception("Failed to parse YAML in %s", self._path)
            return

        if not data or "orders" not in data:
            return

        for entry in data["orders"]:
            try:
                order = StandingOrder(
                    name=entry["name"],
                    scope=entry["scope"],
                    trigger=str(entry["trigger"]),
                    approval=entry["approval"],
                    escalation=entry["escalation"],
                )
                self.orders.append(order)
            except (KeyError, ValueError) as exc:
                log.warning("Skipping invalid standing order: %s", exc)

    def get_heartbeat_orders(self) -> list[StandingOrder]:
        """Return orders triggered during heartbeat."""
        return [o for o in self.orders if o.trigger_kind == "heartbeat"]

    def get_event_orders(self) -> list[StandingOrder]:
        """Return orders triggered by events."""
        return [o for o in self.orders if o.trigger_kind == "event"]

    def get_cron_orders(self) -> list[StandingOrder]:
        """Return orders triggered by cron schedules."""
        return [o for o in self.orders if o.trigger_kind == "cron"]

    def _extract_yaml(self, content: str) -> Optional[str]:
        """Extract the first YAML fenced code block from markdown."""
        pattern = re.compile(r"```ya?ml\s*\n(.*?)```", re.DOTALL)
        m = pattern.search(content)
        return m.group(1) if m else None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_standing_orders.py -v`
Expected: 10 passed

- [ ] **Step 6: Commit**

```bash
git add picoclaw/proactive/__init__.py picoclaw/proactive/orders.py tests/test_standing_orders.py
git commit -m "feat: add StandingOrder model and StandingOrderManager"
```

---

## Task 4: Enhanced Heartbeat — Triage Engine

**Files:**
- Modify: `picoclaw/scheduling/heartbeat.py`
- Test: `tests/test_heartbeat_triage.py`

- [ ] **Step 1: Write failing tests for heartbeat triage**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_heartbeat_triage.py -v`
Expected: FAIL — `HeartbeatService.__init__()` does not accept `event_bus` or `standing_order_mgr` parameters

- [ ] **Step 3: Read the current heartbeat.py to understand exact structure**

Run: `cat picoclaw/scheduling/heartbeat.py`

- [ ] **Step 4: Modify HeartbeatService to accept new dependencies**

Add `event_bus` and `standing_order_mgr` parameters to `__init__`:

In `picoclaw/scheduling/heartbeat.py`, modify the `__init__` signature to add:

```python
    def __init__(
        self,
        command_queue: CommandQueue,
        gateway: "Gateway",
        config: "Config",
        bootstrap_loader: "BootstrapLoader",
        memory_store: "MemoryStore",
        base_dir: Path = Path(".picoclaw"),
        interval: int = 60,
        active_hours: tuple[int, int] = (8, 22),
        channel: str = "heartbeat",
        delivery_queue=None,
        event_bus=None,            # NEW
        standing_order_mgr=None,   # NEW
    ):
```

Store them as instance variables:

```python
        self._event_bus = event_bus
        self._standing_order_mgr = standing_order_mgr
```

- [ ] **Step 5: Add the `_build_triage_prompt` method**

Add this method to `HeartbeatService`:

```python
    def _build_triage_prompt(self) -> str:
        """Build the triage prompt with events, standing orders, and instructions."""
        parts = []

        # Original HEARTBEAT.md instruction
        hb_file = self._base_dir / "HEARTBEAT.md"
        if hb_file.exists():
            instruction = hb_file.read_text().strip()
            if instruction:
                parts.append(f"## Instructions\n{instruction}")

        # Pending events from EventBus
        events_section = self._build_events_section()
        parts.append(events_section)

        # Active standing orders
        orders_section = self._build_orders_section()
        parts.append(orders_section)

        parts.append(
            "\nDecide: What should be surfaced to the user right now? "
            "What can wait? If nothing warrants attention, respond with HEARTBEAT_OK."
        )

        return "\n\n".join(parts)

    def _build_events_section(self) -> str:
        """Drain events from bus and format them."""
        if self._event_bus is None:
            return "## Events\nNo pending events."

        events = self._event_bus.drain()
        if not events:
            return "## Events\nNo pending events."

        lines = [f"## Events ({len(events)} pending)"]
        for ev in events:
            payload_str = ", ".join(f"{k}={v}" for k, v in ev.payload.items())
            lines.append(
                f"- [{ev.priority.name}] {ev.type} from {ev.source}: {payload_str}"
            )
        return "\n".join(lines)

    def _build_orders_section(self) -> str:
        """Format active heartbeat standing orders."""
        if self._standing_order_mgr is None:
            return "## Standing Orders\nNo active standing orders."

        orders = self._standing_order_mgr.get_heartbeat_orders()
        if not orders:
            return "## Standing Orders\nNo active standing orders."

        lines = [f"## Standing Orders ({len(orders)} active)"]
        for o in orders:
            lines.append(
                f"- **{o.name}** (approval={o.approval}): {o.scope}"
            )
        return "\n".join(lines)
```

- [ ] **Step 6: Modify `do_heartbeat` to use triage prompt**

In the `_execute` method's inner `do_heartbeat()` function, replace the line that loads the HEARTBEAT.md instruction and builds the user message. Instead of using the raw instruction text as the user message, call `self._build_triage_prompt()`:

Replace:
```python
instruction = hb_file.read_text().strip()
```

With:
```python
instruction = self._build_triage_prompt()
```

This ensures the triage prompt (which already includes the HEARTBEAT.md content) is used as the full user message for the agent turn.

- [ ] **Step 7: Run tests to verify they pass**

Run: `pytest tests/test_heartbeat_triage.py -v`
Expected: 6 passed

- [ ] **Step 8: Run existing heartbeat tests to verify backward compatibility**

Run: `pytest tests/test_heartbeat_concurrency.py tests/test_scheduling_integration.py -v`
Expected: All existing tests still pass (event_bus and standing_order_mgr default to None)

- [ ] **Step 9: Commit**

```bash
git add picoclaw/scheduling/heartbeat.py tests/test_heartbeat_triage.py
git commit -m "feat: enhance heartbeat with triage prompt, event drain, and standing orders"
```

---

## Task 5: EventBus Wiring to Standing Orders

**Files:**
- Modify: `picoclaw/proactive/orders.py`
- Test: `tests/test_standing_orders.py`

- [ ] **Step 1: Write failing tests for event-triggered standing orders wiring**

Append to `tests/test_standing_orders.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_standing_orders.py::TestStandingOrderManagerWiring -v`
Expected: FAIL with `AttributeError: 'StandingOrderManager' object has no attribute 'wire_event_orders'`

- [ ] **Step 3: Implement `wire_event_orders`**

Add to `StandingOrderManager` in `picoclaw/proactive/orders.py`:

```python
    def wire_event_orders(
        self,
        event_bus: "EventBus",
        callback: Callable[["StandingOrder", "Event"], None],
    ) -> None:
        """Subscribe event-triggered standing orders to the EventBus."""
        for order in self.get_event_orders():
            event_type = order.trigger_arg
            if not event_type:
                continue
            # Use immediate=True for escalation=immediate orders
            immediate = order.escalation == "immediate"
            # Capture order in closure
            def make_handler(o):
                return lambda event: callback(o, event)
            event_bus.subscribe(event_type, make_handler(order), immediate=immediate)
```

Add the necessary import at the top of the file:

```python
from typing import Callable, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.events import Event, EventBus
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_standing_orders.py -v`
Expected: All 13 tests passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/proactive/orders.py tests/test_standing_orders.py
git commit -m "feat: wire event-triggered standing orders to EventBus"
```

---

## Task 6: Webhook Server

**Files:**
- Create: `picoclaw/webhooks/__init__.py`
- Create: `picoclaw/webhooks/server.py`
- Modify: `picoclaw/concurrency/queue.py` (add LANE_WEBHOOK)
- Test: `tests/test_webhooks.py`

- [ ] **Step 1: Create webhooks package init**

```python
# picoclaw/webhooks/__init__.py
```

- [ ] **Step 2: Write failing tests for webhook endpoints**

```python
# tests/test_webhooks.py
import json
import pytest
from unittest.mock import MagicMock, AsyncMock

from picoclaw.events import Event, EventBus, Priority
from picoclaw.webhooks.server import WebhookServer, _parse_priority


class TestParsePriority:
    def test_valid_priorities(self):
        assert _parse_priority("critical") == Priority.CRITICAL
        assert _parse_priority("high") == Priority.HIGH
        assert _parse_priority("normal") == Priority.NORMAL
        assert _parse_priority("low") == Priority.LOW

    def test_case_insensitive(self):
        assert _parse_priority("CRITICAL") == Priority.CRITICAL
        assert _parse_priority("High") == Priority.HIGH

    def test_default_on_invalid(self):
        assert _parse_priority("bogus") == Priority.NORMAL
        assert _parse_priority("") == Priority.NORMAL
        assert _parse_priority(None) == Priority.NORMAL


class TestWebhookServerInit:
    def test_init(self):
        bus = EventBus()
        gateway = MagicMock()
        server = WebhookServer(
            event_bus=bus,
            gateway=gateway,
            secret="test-secret",
            host="127.0.0.1",
            port=18790,
        )
        assert server._host == "127.0.0.1"
        assert server._port == 18790

    def test_auth_check_valid(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret="abc123")
        assert server._check_auth("Bearer abc123") is True

    def test_auth_check_invalid(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret="abc123")
        assert server._check_auth("Bearer wrong") is False
        assert server._check_auth("abc123") is False
        assert server._check_auth("") is False
        assert server._check_auth(None) is False

    def test_no_auth_when_no_secret(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)
        assert server._check_auth(None) is True
        assert server._check_auth("anything") is True


class TestWakeEndpoint:
    def test_wake_publishes_event(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        server._handle_wake({
            "type": "github.ci_failed",
            "payload": {"repo": "picoclaw"},
            "priority": "high",
        })

        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "github.ci_failed"
        assert events[0].source == "webhook"
        assert events[0].payload == {"repo": "picoclaw"}
        assert events[0].priority == Priority.HIGH

    def test_wake_default_priority(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        server._handle_wake({"type": "test", "payload": {}})

        events = bus.drain()
        assert events[0].priority == Priority.NORMAL

    def test_wake_missing_type_raises(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        with pytest.raises(ValueError, match="type"):
            server._handle_wake({"payload": {}})


class TestAgentEndpoint:
    def test_agent_routes_message(self):
        bus = EventBus()
        gateway = MagicMock()
        gateway._router = MagicMock()
        gateway._router.route.return_value = "agent response"
        server = WebhookServer(event_bus=bus, gateway=gateway, secret=None)

        result = server._handle_agent({
            "prompt": "What's the weather?",
            "session": "isolated",
        })

        assert result == "agent response"
        gateway._router.route.assert_called_once()
        call_args = gateway._router.route.call_args[0][0]
        assert call_args.text == "What's the weather?"
        assert call_args.channel == "webhook"

    def test_agent_missing_prompt_raises(self):
        bus = EventBus()
        server = WebhookServer(event_bus=bus, gateway=MagicMock(), secret=None)

        with pytest.raises(ValueError, match="prompt"):
            server._handle_agent({"session": "main"})
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_webhooks.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.webhooks.server'`

- [ ] **Step 4: Add LANE_WEBHOOK constant**

Read `picoclaw/concurrency/queue.py` and add after the existing lane constants:

```python
LANE_WEBHOOK = "webhook"
```

Also update the `__init__.py` to export it (read `picoclaw/concurrency/__init__.py` first to see current exports).

- [ ] **Step 5: Implement WebhookServer**

```python
# picoclaw/webhooks/server.py
from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any

from picoclaw.channels.base import InboundMessage
from picoclaw.events import Event, Priority

if TYPE_CHECKING:
    from picoclaw.events import EventBus
    from picoclaw.gateway.server import Gateway

log = logging.getLogger(__name__)


def _parse_priority(value: Any) -> Priority:
    """Parse a priority string, defaulting to NORMAL."""
    if not value:
        return Priority.NORMAL
    try:
        return Priority[str(value).upper()]
    except KeyError:
        return Priority.NORMAL


class WebhookServer:
    """Lightweight HTTP server for /hooks/wake and /hooks/agent endpoints."""

    def __init__(
        self,
        event_bus: "EventBus",
        gateway: "Gateway",
        secret: str | None = None,
        host: str = "127.0.0.1",
        port: int = 18790,
    ) -> None:
        self._event_bus = event_bus
        self._gateway = gateway
        self._secret = secret
        self._host = host
        self._port = port
        self._thread: threading.Thread | None = None
        self._app = None
        self._runner = None

    def _check_auth(self, auth_header: str | None) -> bool:
        """Validate Bearer token. If no secret configured, allow all."""
        if self._secret is None:
            return True
        if not auth_header:
            return False
        return auth_header == f"Bearer {self._secret}"

    def _handle_wake(self, body: dict) -> None:
        """Process a /hooks/wake request — publish event to EventBus."""
        if "type" not in body:
            raise ValueError("Missing required field: type")

        event = Event(
            type=body["type"],
            source="webhook",
            payload=body.get("payload", {}),
            priority=_parse_priority(body.get("priority")),
        )
        self._event_bus.publish(event)
        log.info("Webhook wake: published event %s (priority=%s)", event.type, event.priority.name)

    def _handle_agent(self, body: dict) -> str:
        """Process a /hooks/agent request — trigger an agent turn."""
        if "prompt" not in body:
            raise ValueError("Missing required field: prompt")

        message = InboundMessage(
            text=body["prompt"],
            sender_id="webhook",
            channel="webhook",
            peer_id="webhook",
            raw={"source": "webhook", "session": body.get("session", "isolated")},
        )
        response = self._gateway._router.route(message)
        log.info("Webhook agent: routed prompt, got %d char response", len(response or ""))
        return response

    def start(self) -> None:
        """Start the webhook HTTP server in a background thread."""
        try:
            from aiohttp import web
        except ImportError:
            log.warning("aiohttp not installed — webhook server disabled. Install with: pip install aiohttp")
            return

        import asyncio

        app = web.Application()
        app.router.add_post("/hooks/wake", self._aio_wake)
        app.router.add_post("/hooks/agent", self._aio_agent)
        self._app = app

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            runner = web.AppRunner(app)
            loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, self._host, self._port)
            loop.run_until_complete(site.start())
            log.info("Webhook server listening on %s:%d", self._host, self._port)
            loop.run_forever()

        self._thread = threading.Thread(target=run, daemon=True, name="webhook-server")
        self._thread.start()

    def stop(self) -> None:
        """Stop the webhook server."""
        # Daemon thread will be cleaned up on process exit
        self._thread = None

    async def _aio_wake(self, request) -> "web.Response":
        from aiohttp import web

        if not self._check_auth(request.headers.get("Authorization")):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            body = await request.json()
            self._handle_wake(body)
            return web.json_response({"status": "ok"})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            log.exception("Error in /hooks/wake")
            return web.json_response({"error": "internal"}, status=500)

    async def _aio_agent(self, request) -> "web.Response":
        from aiohttp import web

        if not self._check_auth(request.headers.get("Authorization")):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            body = await request.json()
            response = self._handle_agent(body)
            return web.json_response({"status": "ok", "response": response})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            log.exception("Error in /hooks/agent")
            return web.json_response({"error": "internal"}, status=500)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_webhooks.py -v`
Expected: All 11 tests passed

- [ ] **Step 7: Commit**

```bash
git add picoclaw/webhooks/__init__.py picoclaw/webhooks/server.py picoclaw/concurrency/queue.py picoclaw/concurrency/__init__.py tests/test_webhooks.py
git commit -m "feat: add webhook server with /hooks/wake and /hooks/agent endpoints"
```

---

## Task 7: CLI Startup Wiring

**Files:**
- Modify: `picoclaw/cli/main.py`
- Test: `tests/test_proactive_integration.py`

- [ ] **Step 1: Read current cli/main.py to understand exact wiring**

Run: `cat picoclaw/cli/main.py`

Identify the exact location where HeartbeatService and CronService are created (around steps 16-17 of the startup sequence).

- [ ] **Step 2: Write integration test**

```python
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
        # Setup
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

        # Publish event
        bus.publish(Event(
            type="github.ci_failed",
            source="github_monitor",
            payload={"repo": "picoclaw", "branch": "main"},
            priority=Priority.HIGH,
        ))

        # Build triage prompt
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

        # Simulate webhook call
        webhook._handle_wake({
            "type": "external.alert",
            "payload": {"msg": "server down"},
            "priority": "critical",
        })

        # Build heartbeat triage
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
```

- [ ] **Step 3: Run integration tests to verify they pass**

Run: `pytest tests/test_proactive_integration.py -v`
Expected: All 3 tests passed (these test already-implemented code wired together)

- [ ] **Step 4: Modify cli/main.py to wire new components**

After reading the file, make these changes:

**Add imports** at the top:

```python
from picoclaw.events import EventBus
from picoclaw.proactive.orders import StandingOrderManager
from picoclaw.webhooks.server import WebhookServer
```

**Create EventBus** (add after MemoryStore creation, before HeartbeatService):

```python
event_bus = EventBus()
```

**Create StandingOrderManager** (add after EventBus):

```python
standing_order_mgr = StandingOrderManager(base_dir / "STANDING_ORDERS.md")
standing_order_mgr.load()
```

**Pass to HeartbeatService** (modify existing HeartbeatService creation):

Add `event_bus=event_bus` and `standing_order_mgr=standing_order_mgr` to the HeartbeatService constructor call.

**Wire event-triggered standing orders** (add after standing_order_mgr.load()):

```python
def _on_standing_order_event(order, event):
    log.info("Standing order '%s' triggered by event %s", order.name, event.type)
    # For immediate escalation, trigger heartbeat
    if order.escalation == "immediate":
        heartbeat_service.trigger()

standing_order_mgr.wire_event_orders(event_bus, callback=_on_standing_order_event)
```

**Create WebhookServer** (add after GatewayServer creation):

```python
webhook_secret = getattr(config, "webhook_secret", None)
webhook_port = getattr(config, "webhook_port", 18790)
webhook_server = WebhookServer(
    event_bus=event_bus,
    gateway=gateway,
    secret=webhook_secret,
    host="127.0.0.1",
    port=webhook_port,
)
```

**Start WebhookServer** (add in the service start section):

```python
webhook_server.start()
```

- [ ] **Step 5: Run all tests to verify nothing is broken**

Run: `pytest tests/ -v --timeout=30`
Expected: All tests pass

- [ ] **Step 6: Commit**

```bash
git add picoclaw/cli/main.py tests/test_proactive_integration.py
git commit -m "feat: wire EventBus, StandingOrderManager, and WebhookServer into CLI startup"
```

---

## Task 8: Create Example STANDING_ORDERS.md

**Files:**
- Create: `.picoclaw/STANDING_ORDERS.md` (example file, not in picoclaw package)

- [ ] **Step 1: Create the example standing orders file**

```markdown
# Standing Orders

Define what the agent is authorized to do proactively.

```yaml
orders:
  - name: morning-briefing
    scope: "Compile a brief summary of weather, calendar, and any overnight notifications"
    trigger: heartbeat
    approval: none
    escalation: never

  - name: end-of-day-review
    scope: "Summarize what was accomplished today and suggest tomorrow's priorities"
    trigger: heartbeat
    approval: none
    escalation: never
```

## Trigger Types

- `heartbeat` — evaluated each heartbeat cycle
- `event(type)` — fires when a matching event arrives (e.g., `event(github.ci_failed)`)
- `cron(expr)` — runs on a cron schedule (e.g., `cron(0 9 * * *)`)

## Approval Levels

- `none` — fully autonomous
- `confirm` — ask before acting
- `escalate` — flag to user immediately

## Escalation Levels

- `never` — only during normal heartbeat
- `on_error` — interrupt if action fails
- `immediate` — bypass quiet hours
```

- [ ] **Step 2: Commit**

```bash
git add .picoclaw/STANDING_ORDERS.md
git commit -m "docs: add example STANDING_ORDERS.md with usage guide"
```

---

## Summary

| Task | Component | New Files | Tests |
|---|---|---|---|
| 1 | Event types | `events/types.py`, `events/__init__.py` | 6 |
| 2 | EventBus | `events/bus.py` | 9 |
| 3 | Standing orders model | `proactive/orders.py`, `proactive/__init__.py` | 10 |
| 4 | Heartbeat triage | Modified `scheduling/heartbeat.py` | 6 |
| 5 | Standing order → EventBus wiring | Modified `proactive/orders.py` | 3 |
| 6 | Webhook server | `webhooks/server.py`, `webhooks/__init__.py` | 11 |
| 7 | CLI wiring + integration | Modified `cli/main.py` | 3 |
| 8 | Example STANDING_ORDERS.md | `.picoclaw/STANDING_ORDERS.md` | 0 |
| **Total** | | **10 new files, 3 modified** | **48 tests** |
