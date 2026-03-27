# Sessions Spawn Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add async internal delegation so a parent agent can spawn child agents for sub-tasks, with configurable nesting, concurrency limits, and announce-based result delivery.

**Architecture:** Tool-only approach — a `SpawnManager` tracks active spawns and enforces limits, a `SessionsSpawnTool` exposes spawn to the LLM, and an `Announcer` injects child results back into the parent session via `Gateway.submit()`. Children run on a dedicated `LANE_SUBAGENT` concurrency lane.

**Tech Stack:** Python stdlib only (`threading`, `uuid`, `dataclasses`, `datetime`, `Timer`). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-03-26-sessions-spawn-design.md`

---

## File Structure

### New Files

| File | Responsibility |
|------|---------------|
| `picoclaw/spawning/__init__.py` | Package exports: `SpawnManager`, `SpawnRecord`, `Announcer` |
| `picoclaw/spawning/manager.py` | `SpawnRecord` dataclass, `SpawnManager` class (registry, limits, timeout, cleanup) |
| `picoclaw/spawning/announce.py` | `Announcer` class (builds synthetic `InboundMessage`, submits via `Gateway`) |
| `picoclaw/tools/builtin/spawning.py` | `SessionsSpawnTool` class (extends `Tool`) |
| `tests/test_spawn_manager.py` | Unit tests for `SpawnManager` |
| `tests/test_announcer.py` | Unit tests for `Announcer` |
| `tests/test_sessions_spawn_tool.py` | Unit tests for `SessionsSpawnTool` |
| `tests/test_spawn_router.py` | Unit tests for `Router._route_announce()` |
| `tests/test_spawn_integration.py` | Integration test: full spawn→announce→parent-turn cycle |

### Modified Files

| File | What Changes |
|------|-------------|
| `picoclaw/core/config.py:17-54` | Add 3 spawn config fields + env var loading |
| `picoclaw/channels/base.py:14-22` | Add `target_session_key` field to `InboundMessage` |
| `picoclaw/routing/session_key.py:1-32` | Add `parse_agent_id()` helper |
| `picoclaw/routing/router.py:43-84` | Add `_route_announce()` method + early return |
| `picoclaw/gateway/server.py:67-72` | Add `"internal"` to `_resolve_output()` |
| `picoclaw/concurrency/queue.py:8-10` | Add `LANE_SUBAGENT` constant |
| `picoclaw/cli/main.py:194-221` | Wire `SpawnManager`, `Announcer`, register tool |

---

## Task 1: Config Fields + LANE_SUBAGENT Constant

**Files:**
- Modify: `picoclaw/core/config.py:17-54`
- Modify: `picoclaw/concurrency/queue.py:8-10`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write failing tests for new config fields**

Add to `tests/test_config.py`:

```python
def test_spawn_config_defaults():
    config = Config()
    assert config.spawn_max_per_parent == 5
    assert config.spawn_max_global == 8
    assert config.spawn_max_depth == 2


def test_spawn_config_from_env(monkeypatch):
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_PER_PARENT", "3")
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_GLOBAL", "10")
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_DEPTH", "4")
    config = Config.load()
    assert config.spawn_max_per_parent == 3
    assert config.spawn_max_global == 10
    assert config.spawn_max_depth == 4


def test_spawn_max_depth_capped_at_5(monkeypatch):
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_DEPTH", "99")
    config = Config.load()
    assert config.spawn_max_depth == 5
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config.py::test_spawn_config_defaults tests/test_config.py::test_spawn_config_from_env tests/test_config.py::test_spawn_max_depth_capped_at_5 -v`
Expected: FAIL with `AttributeError`

- [ ] **Step 3: Add config fields to Config dataclass**

In `picoclaw/core/config.py`, add after line 53 (`total_token_cap`):

```python
    # Spawning
    spawn_max_per_parent: int = 5
    spawn_max_global: int = 8
    spawn_max_depth: int = 2
```

In `_load_from_env()`, add at the end:

```python
        if val := os.getenv("PICOCLAW_SPAWN_MAX_PER_PARENT"):
            try:
                self.spawn_max_per_parent = int(val)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_PER_PARENT '{val}', using default: {self.spawn_max_per_parent}")
        if val := os.getenv("PICOCLAW_SPAWN_MAX_GLOBAL"):
            try:
                self.spawn_max_global = int(val)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_GLOBAL '{val}', using default: {self.spawn_max_global}")
        if val := os.getenv("PICOCLAW_SPAWN_MAX_DEPTH"):
            try:
                depth = int(val)
                self.spawn_max_depth = min(depth, 5)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_DEPTH '{val}', using default: {self.spawn_max_depth}")
```

- [ ] **Step 4: Add LANE_SUBAGENT constant**

In `picoclaw/concurrency/queue.py`, add after line 10 (`LANE_HEARTBEAT = "heartbeat"`):

```python
LANE_SUBAGENT = "subagent"
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_config.py -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/core/config.py picoclaw/concurrency/queue.py tests/test_config.py
git commit -m "feat(spawn): add spawn config fields and LANE_SUBAGENT constant"
```

---

## Task 2: InboundMessage + parse_agent_id

**Files:**
- Modify: `picoclaw/channels/base.py:14-22`
- Modify: `picoclaw/routing/session_key.py`
- Test: `tests/test_channel_base.py`, `tests/test_session_key.py`

- [ ] **Step 1: Write failing test for target_session_key on InboundMessage**

Add to `tests/test_channel_base.py`:

```python
def test_inbound_message_target_session_key_default():
    msg = InboundMessage(text="hello", sender_id="user1")
    assert msg.target_session_key is None


def test_inbound_message_target_session_key_set():
    msg = InboundMessage(
        text="hello", sender_id="user1",
        target_session_key="agent:luna:direct:user1",
    )
    assert msg.target_session_key == "agent:luna:direct:user1"
```

- [ ] **Step 2: Write failing test for parse_agent_id**

Add to `tests/test_session_key.py`:

```python
from picoclaw.routing.session_key import parse_agent_id


def test_parse_agent_id_simple():
    assert parse_agent_id("agent:luna:direct:user1") == "luna"


def test_parse_agent_id_with_subagent():
    assert parse_agent_id("agent:luna:direct:user1:subagent:abc123") == "luna"


def test_parse_agent_id_main_scope():
    assert parse_agent_id("agent:sage:main") == "sage"


def test_parse_agent_id_fallback():
    assert parse_agent_id("unexpected-format") == "default"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_channel_base.py::test_inbound_message_target_session_key_default tests/test_channel_base.py::test_inbound_message_target_session_key_set tests/test_session_key.py::test_parse_agent_id_simple tests/test_session_key.py::test_parse_agent_id_with_subagent tests/test_session_key.py::test_parse_agent_id_main_scope tests/test_session_key.py::test_parse_agent_id_fallback -v`
Expected: FAIL

- [ ] **Step 4: Add target_session_key to InboundMessage**

In `picoclaw/channels/base.py`, add after line 21 (`raw: dict = ...`):

```python
    target_session_key: str | None = None
```

- [ ] **Step 5: Add parse_agent_id to session_key.py**

In `picoclaw/routing/session_key.py`, add at the end:

```python
def parse_agent_id(session_key: str) -> str:
    """Extract agent_id from a session key.

    Session keys follow the format 'agent:{agent_id}:...'.
    Returns 'default' if the format is unexpected.
    """
    parts = session_key.split(":")
    if len(parts) >= 2 and parts[0] == "agent":
        return parts[1]
    return "default"
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_channel_base.py tests/test_session_key.py -v`
Expected: ALL PASS

- [ ] **Step 7: Commit**

```bash
git add picoclaw/channels/base.py picoclaw/routing/session_key.py tests/test_channel_base.py tests/test_session_key.py
git commit -m "feat(spawn): add target_session_key to InboundMessage and parse_agent_id helper"
```

---

## Task 3: SpawnManager

**Files:**
- Create: `picoclaw/spawning/__init__.py`
- Create: `picoclaw/spawning/manager.py`
- Test: `tests/test_spawn_manager.py`

- [ ] **Step 1: Write failing tests for SpawnRecord and SpawnManager**

Create `tests/test_spawn_manager.py`:

```python
import pytest
import time
from unittest.mock import MagicMock
from picoclaw.spawning.manager import SpawnManager, SpawnRecord


def test_spawn_creates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    record = mgr.spawn(
        parent_session_key="agent:luna:direct:user1",
        agent_id="luna",
        task="research topic X",
    )
    assert record.status == "pending"
    assert record.agent_id == "luna"
    assert record.task == "research topic X"
    assert record.depth == 1
    assert record.child_session_key == f"agent:luna:direct:user1:subagent:{record.run_id}"


def test_spawn_depth_computation():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=3)
    assert mgr.current_depth("agent:luna:direct:user1") == 0
    assert mgr.current_depth("agent:luna:direct:user1:subagent:abc") == 1
    assert mgr.current_depth("agent:luna:direct:user1:subagent:abc:subagent:def") == 2


def test_spawn_rejects_at_max_per_parent():
    mgr = SpawnManager(max_per_parent=2, max_global=8, max_depth=2)
    parent = "agent:luna:direct:user1"
    mgr.spawn(parent, "luna", "task1")
    mgr.spawn(parent, "luna", "task2")
    with pytest.raises(ValueError, match="per-parent"):
        mgr.spawn(parent, "luna", "task3")


def test_spawn_rejects_at_max_global():
    mgr = SpawnManager(max_per_parent=5, max_global=2, max_depth=2)
    mgr.spawn("agent:luna:direct:user1", "luna", "task1")
    mgr.spawn("agent:luna:direct:user2", "luna", "task2")
    with pytest.raises(ValueError, match="global"):
        mgr.spawn("agent:luna:direct:user3", "luna", "task3")


def test_spawn_rejects_at_max_depth():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=1)
    parent = "agent:luna:direct:user1:subagent:abc"
    with pytest.raises(ValueError, match="depth"):
        mgr.spawn(parent, "luna", "task")


def test_on_complete_updates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_complete(record.run_id, "the result")
    assert record.status == "completed"
    assert record.result == "the result"
    announcer.announce.assert_called_once_with(record)


def test_on_complete_noop_if_cancelled():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    record._cancelled = True
    mgr.on_complete(record.run_id, "late result")
    assert record.status != "completed"
    announcer.announce.assert_not_called()


def test_timeout_sets_cancelled_and_announces():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task", timeout_seconds=1)
    # Directly call _on_timeout to test the handler
    mgr._on_timeout(record.run_id)
    assert record.status == "timed_out"
    assert record._cancelled is True
    announcer.announce.assert_called_once_with(record)


def test_timeout_noop_if_already_completed():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task", timeout_seconds=1)
    mgr.on_complete(record.run_id, "done")
    announcer.reset_mock()
    # Timeout fires after completion — should no-op
    mgr._on_timeout(record.run_id)
    assert record.status == "completed"
    announcer.announce.assert_not_called()


def test_on_failed_updates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_failed(record.run_id, "something broke")
    assert record.status == "failed"
    assert record.result == "something broke"
    announcer.announce.assert_called_once_with(record)


def test_get_active_returns_pending_and_running():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    parent = "agent:luna:direct:user1"
    r1 = mgr.spawn(parent, "luna", "task1")
    r2 = mgr.spawn(parent, "luna", "task2")
    mgr.on_complete(r1.run_id, "done")
    active = mgr.get_active(parent)
    assert len(active) == 1
    assert active[0].run_id == r2.run_id


def test_completed_records_free_capacity():
    mgr = SpawnManager(max_per_parent=2, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    parent = "agent:luna:direct:user1"
    r1 = mgr.spawn(parent, "luna", "task1")
    mgr.spawn(parent, "luna", "task2")
    mgr.on_complete(r1.run_id, "done")
    # Should succeed now — one slot freed
    r3 = mgr.spawn(parent, "luna", "task3")
    assert r3.status == "pending"


def test_lazy_cleanup_prunes_old_records():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_complete(record.run_id, "done")
    # Simulate age > 60 minutes
    record.created_at = record.created_at.__class__(2000, 1, 1)
    # Trigger cleanup via another spawn
    mgr.spawn("agent:luna:direct:user2", "luna", "task2")
    assert record.run_id not in mgr._records
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_spawn_manager.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Create spawning package**

Create `picoclaw/spawning/__init__.py`:

```python
from picoclaw.spawning.manager import SpawnManager, SpawnRecord

__all__ = ["SpawnManager", "SpawnRecord"]
```

- [ ] **Step 4: Implement SpawnManager**

Create `picoclaw/spawning/manager.py`:

```python
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from threading import Timer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.spawning.announce import Announcer


@dataclass
class SpawnRecord:
    run_id: str
    parent_session_key: str
    child_session_key: str
    agent_id: str
    task: str
    status: str  # pending | running | completed | failed | timed_out
    depth: int
    created_at: datetime
    timeout_seconds: int | None = None
    result: str | None = None
    _cancelled: bool = field(default=False, repr=False)
    _timer: Timer | None = field(default=None, repr=False)


class SpawnManager:
    CLEANUP_AGE = timedelta(minutes=60)

    def __init__(self, max_per_parent: int, max_global: int, max_depth: int):
        self._max_per_parent = max_per_parent
        self._max_global = max_global
        self._max_depth = max_depth
        self._lock = threading.Lock()
        self._records: dict[str, SpawnRecord] = {}
        self._announcer: "Announcer | None" = None

    def set_announcer(self, announcer: "Announcer") -> None:
        self._announcer = announcer

    def current_depth(self, session_key: str) -> int:
        return session_key.count(":subagent:")

    def spawn(
        self,
        parent_session_key: str,
        agent_id: str,
        task: str,
        timeout_seconds: int | None = 300,
    ) -> SpawnRecord:
        with self._lock:
            self._cleanup_stale()

            depth = self.current_depth(parent_session_key) + 1
            if depth > self._max_depth:
                raise ValueError(
                    f"Max spawn depth exceeded ({depth} > {self._max_depth})"
                )

            active_for_parent = sum(
                1 for r in self._records.values()
                if r.parent_session_key == parent_session_key
                and r.status in ("pending", "running")
            )
            if active_for_parent >= self._max_per_parent:
                raise ValueError(
                    f"Max per-parent spawn limit reached "
                    f"({active_for_parent}/{self._max_per_parent})"
                )

            active_global = sum(
                1 for r in self._records.values()
                if r.status in ("pending", "running")
            )
            if active_global >= self._max_global:
                raise ValueError(
                    f"Max global spawn limit reached "
                    f"({active_global}/{self._max_global})"
                )

            run_id = uuid.uuid4().hex[:12]
            child_session_key = f"{parent_session_key}:subagent:{run_id}"

            record = SpawnRecord(
                run_id=run_id,
                parent_session_key=parent_session_key,
                child_session_key=child_session_key,
                agent_id=agent_id,
                task=task,
                status="pending",
                depth=depth,
                created_at=datetime.now(timezone.utc),
                timeout_seconds=timeout_seconds,
            )

            if timeout_seconds and timeout_seconds > 0:
                timer = Timer(timeout_seconds, self._on_timeout, args=[run_id])
                timer.daemon = True
                record._timer = timer
                timer.start()

            self._records[run_id] = record
            return record

    def get_active(self, parent_session_key: str) -> list[SpawnRecord]:
        with self._lock:
            return [
                r for r in self._records.values()
                if r.parent_session_key == parent_session_key
                and r.status in ("pending", "running")
            ]

    def on_complete(self, run_id: str, result: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record._cancelled:
                return
            if record._timer:
                record._timer.cancel()
            record.status = "completed"
            record.result = result

        if self._announcer:
            self._announcer.announce(record)

    def on_failed(self, run_id: str, error: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record._cancelled:
                return
            if record._timer:
                record._timer.cancel()
            record.status = "failed"
            record.result = error

        if self._announcer:
            self._announcer.announce(record)

    def _on_timeout(self, run_id: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record.status in ("completed", "failed"):
                return
            record._cancelled = True
            record.status = "timed_out"
            record.result = record.result or "Task timed out"

        if self._announcer:
            self._announcer.announce(record)

    def _cleanup_stale(self) -> None:
        """Remove records that finished more than CLEANUP_AGE ago. Must hold lock."""
        now = datetime.now(timezone.utc)
        to_remove = [
            rid for rid, r in self._records.items()
            if r.status in ("completed", "failed", "timed_out")
            and (now - r.created_at) > self.CLEANUP_AGE
        ]
        for rid in to_remove:
            del self._records[rid]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_spawn_manager.py -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/spawning/ tests/test_spawn_manager.py
git commit -m "feat(spawn): add SpawnManager with concurrency limits and timeout"
```

---

## Task 4: Announcer

**Files:**
- Create: `picoclaw/spawning/announce.py`
- Modify: `picoclaw/spawning/__init__.py`
- Test: `tests/test_announcer.py`

- [ ] **Step 1: Write failing tests for Announcer**

Create `tests/test_announcer.py`:

```python
from unittest.mock import MagicMock, call
from datetime import datetime, timezone
from picoclaw.spawning.announce import Announcer
from picoclaw.spawning.manager import SpawnRecord


def _make_record(**overrides) -> SpawnRecord:
    defaults = dict(
        run_id="abc123",
        parent_session_key="agent:luna:direct:user1",
        child_session_key="agent:luna:direct:user1:subagent:abc123",
        agent_id="luna",
        task="research topic X",
        status="completed",
        depth=1,
        created_at=datetime.now(timezone.utc),
        result="The research found Y.",
    )
    defaults.update(overrides)
    return SpawnRecord(**defaults)


def test_announce_calls_gateway_submit():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record()
    announcer.announce(record)
    gateway.submit.assert_called_once()


def test_announce_message_format():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record()
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert msg.sender_id == "system"
    assert msg.channel == "internal"
    assert msg.target_session_key == "agent:luna:direct:user1"
    assert "luna" in msg.text
    assert "research topic X" in msg.text
    assert "The research found Y." in msg.text
    assert "completed" in msg.text


def test_announce_failed_status():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record(status="failed", result="Error: something broke")
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert "failed" in msg.text
    assert "Error: something broke" in msg.text


def test_announce_timed_out_status():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record(status="timed_out", result="Task timed out")
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert "timed_out" in msg.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_announcer.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement Announcer**

Create `picoclaw/spawning/announce.py`:

```python
from typing import TYPE_CHECKING

from picoclaw.channels.base import InboundMessage
from picoclaw.spawning.manager import SpawnRecord

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway


class Announcer:
    def __init__(self, gateway: "Gateway"):
        self._gateway = gateway

    def announce(self, record: SpawnRecord) -> None:
        text = (
            f"[Delegation result from {record.agent_id} "
            f"(run_id: {record.run_id})]\n"
            f"Task: {record.task}\n"
            f"Status: {record.status}\n\n"
            f"{record.result}"
        )
        msg = InboundMessage(
            text=text,
            sender_id="system",
            channel="internal",
            account_id="system",
            peer_id=f"subagent:{record.run_id}",
            target_session_key=record.parent_session_key,
        )
        self._gateway.submit(msg)
```

- [ ] **Step 4: Update spawning __init__.py**

Update `picoclaw/spawning/__init__.py`:

```python
from picoclaw.spawning.manager import SpawnManager, SpawnRecord
from picoclaw.spawning.announce import Announcer

__all__ = ["SpawnManager", "SpawnRecord", "Announcer"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_announcer.py -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/spawning/ tests/test_announcer.py
git commit -m "feat(spawn): add Announcer for injecting child results"
```

---

## Task 5: Router + Gateway Changes

**Files:**
- Modify: `picoclaw/routing/router.py:43-84`
- Modify: `picoclaw/gateway/server.py:67-72`
- Test: `tests/test_spawn_router.py`

- [ ] **Step 1: Write failing tests for _route_announce**

Create `tests/test_spawn_router.py`:

```python
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.routing.router import Router
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.channels.base import InboundMessage
from picoclaw.core.config import Config


@pytest.fixture
def router_with_announce(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"

    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna"))

    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))

    from picoclaw.sessions import SessionStore
    store = SessionStore(tmp_path)

    return Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(
            parse=MagicMock(return_value=MagicMock(handled=False))
        ),
    )


def test_route_dispatches_to_route_announce(router_with_announce):
    """When target_session_key is set, route() should call _route_announce."""
    router = router_with_announce
    msg = InboundMessage(
        text="[Delegation result]",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    # Mock _route_announce to verify dispatch
    router._route_announce = MagicMock(return_value="processed")
    result = router.route(msg)
    router._route_announce.assert_called_once_with(msg)
    assert result == "processed"


def test_route_announce_skips_command_handler(router_with_announce):
    """Command handler should NOT be called for announce messages."""
    router = router_with_announce
    # Pre-create the session
    router._store.get_or_create_session("agent:luna:direct:user1")

    msg = InboundMessage(
        text="/help",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    # Mock create_agent_loop to avoid LLM calls
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    router.route(msg)

    # Command handler factory should NOT have been called
    # (it's called in normal route, not _route_announce)
    mock_loop.run.assert_called_once_with("/help")


def test_route_announce_extracts_agent_id(router_with_announce):
    """Agent ID should be extracted from the session key."""
    router = router_with_announce
    router._store.get_or_create_session("agent:luna:direct:user1")

    msg = InboundMessage(
        text="result text",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    router.route(msg)

    router._agent_manager.create_agent_loop.assert_called_once_with(
        "luna", [], channel="internal"
    )


def test_normal_route_unaffected(router_with_announce):
    """Normal messages (no target_session_key) should route normally."""
    router = router_with_announce
    msg = InboundMessage(
        text="hello",
        sender_id="user1",
        channel="cli",
        peer_id="user1",
    )
    mock_loop = MagicMock()
    mock_loop.run.return_value = "hi"
    mock_loop.messages = []
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    result = router.route(msg)
    assert result == "hi"


def test_route_injects_session_key_on_spawn_tool(router_with_announce):
    """Router should set parent_session_key on SessionsSpawnTool before agent.run()."""
    from picoclaw.tools.builtin.spawning import SessionsSpawnTool
    router = router_with_announce

    spawn_tool = MagicMock(spec=SessionsSpawnTool)
    spawn_tool.parent_session_key = ""
    spawn_tool.name = "sessions_spawn"

    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    mock_loop.tools = {"sessions_spawn": spawn_tool}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    msg = InboundMessage(
        text="result text",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    router.route(msg)
    assert spawn_tool.parent_session_key == "agent:luna:direct:user1"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_spawn_router.py -v`
Expected: FAIL (no `_route_announce` method)

- [ ] **Step 3: Implement Router._route_announce**

In `picoclaw/routing/router.py`, add import at top:

```python
from picoclaw.routing.session_key import build_session_key, parse_agent_id
```

In the `route()` method, add at line 43 (before existing logic):

```python
    def route(self, inbound: InboundMessage) -> str:
        if inbound.target_session_key:
            return self._route_announce(inbound)

        # ... existing code unchanged ...
```

At the end of the existing `route()` method, before `response = agent.run(inbound.text)` (line 81), add session key injection:

```python
        session_key = build_session_key(
            agent_id=agent_id,
            channel=inbound.channel,
            account_id=inbound.account_id,
            peer_id=inbound.peer_id,
            dm_scope=dm_scope,
        )
        # ... existing session loading code ...

        agent = self._agent_manager.create_agent_loop(
            agent_id, self._tools, channel=inbound.channel
        )
        # Inject session key into sessions_spawn tool
        self._inject_session_key(agent, session_key)
        if messages:
            agent.messages = messages
        response = agent.run(inbound.text)
```

Add helper methods after `route()`:

```python
    def _inject_session_key(self, agent_loop, session_key: str) -> None:
        """Set parent_session_key on SessionsSpawnTool if registered."""
        from picoclaw.tools.builtin.spawning import SessionsSpawnTool
        for tool in agent_loop.tools.values():
            if isinstance(tool, SessionsSpawnTool):
                tool.parent_session_key = session_key

    def _route_announce(self, inbound: InboundMessage) -> str:
        """Route an announce message directly to a parent session."""
        session_key = inbound.target_session_key
        agent_id = parse_agent_id(session_key)

        session_id = self._store.get_or_create_session(session_key)
        messages = self._store.load_session(session_id)

        agent = self._agent_manager.create_agent_loop(
            agent_id, self._tools, channel="internal"
        )
        self._inject_session_key(agent, session_key)
        if messages:
            agent.messages = messages
        response = agent.run(inbound.text)

        self._store.save_turn(agent.messages)
        return response
```

- [ ] **Step 4: Update Gateway._resolve_output**

In `picoclaw/gateway/server.py`, change line 68:

```python
        if message.channel in ("heartbeat", "cron", "internal"):
```

- [ ] **Step 5: Write test for Gateway internal channel resolution**

Add to `tests/test_spawn_router.py`:

```python
from picoclaw.gateway.server import Gateway


def test_gateway_resolves_internal_to_output_channel():
    """Internal channel messages should resolve to the configured output channel."""
    router = MagicMock()
    gateway = Gateway(router)
    mock_cli = MagicMock()
    mock_cli.name = "cli"
    gateway.register_channel(mock_cli)
    gateway.set_output_channel("cli")

    msg = InboundMessage(
        text="announce", sender_id="system", channel="internal",
    )
    channel, peer_id = gateway._resolve_output(msg)
    assert channel == mock_cli
    assert peer_id == "system"
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_spawn_router.py tests/test_router.py -v`
Expected: ALL PASS

- [ ] **Step 7: Commit**

```bash
git add picoclaw/routing/router.py picoclaw/gateway/server.py tests/test_spawn_router.py
git commit -m "feat(spawn): add _route_announce to Router and internal channel to Gateway"
```

---

## Task 6: SessionsSpawnTool

**Files:**
- Create: `picoclaw/tools/builtin/spawning.py`
- Test: `tests/test_sessions_spawn_tool.py`

- [ ] **Step 1: Write failing tests for SessionsSpawnTool**

Create `tests/test_sessions_spawn_tool.py`:

```python
import json
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.tools.builtin.spawning import SessionsSpawnTool
from picoclaw.spawning.manager import SpawnManager, SpawnRecord
from picoclaw.tools.base import SafetyLevel


@pytest.fixture
def spawn_tool():
    spawn_manager = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    agent_manager = MagicMock()
    command_queue = MagicMock()
    tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir="/tmp/test_sessions",
        parent_tools={},
    )
    tool.parent_session_key = "agent:luna:direct:user1"
    return tool


def test_tool_name():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    assert tool.name == "sessions_spawn"


def test_tool_safety_level():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    assert tool.safety_level == SafetyLevel.MODERATE


def test_tool_has_parameters():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    params = tool.parameters
    assert "task" in params["properties"]
    assert "task" in params.get("required", [])


def test_execute_returns_accepted(spawn_tool):
    result = json.loads(spawn_tool.execute(task="do something"))
    assert result["status"] == "accepted"
    assert "run_id" in result
    assert "child_session_key" in result


def test_execute_enqueues_on_subagent_lane(spawn_tool):
    spawn_tool.execute(task="do something")
    spawn_tool._command_queue.enqueue.assert_called_once()
    call_args = spawn_tool._command_queue.enqueue.call_args
    assert call_args[0][0] == "subagent"


def test_execute_rejects_at_limit(spawn_tool):
    spawn_tool._spawn_manager = SpawnManager(max_per_parent=1, max_global=8, max_depth=2)
    announcer = MagicMock()
    spawn_tool._spawn_manager.set_announcer(announcer)
    spawn_tool._spawn_manager.spawn("agent:luna:direct:user1", "luna", "existing")
    result = json.loads(spawn_tool.execute(task="another"))
    assert result["status"] == "rejected"
    assert "per-parent" in result["reason"]


def test_execute_defaults_agent_to_parent(spawn_tool):
    """When agent_id is not specified, it should be parsed from parent session key."""
    result = json.loads(spawn_tool.execute(task="do something"))
    assert result["status"] == "accepted"


def test_execute_validates_extra_tools(spawn_tool):
    """extra_tools must be tools the parent actually has."""
    result = json.loads(spawn_tool.execute(
        task="do something", extra_tools=["nonexistent_tool"]
    ))
    assert result["status"] == "rejected"
    assert "not available" in result["reason"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_sessions_spawn_tool.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement SessionsSpawnTool**

Create `picoclaw/tools/builtin/spawning.py`:

```python
import json
import logging
from copy import copy
from pathlib import Path
from typing import TYPE_CHECKING

from picoclaw.core.config import SafetyMode
from picoclaw.core.message import Message
from picoclaw.routing.session_key import parse_agent_id
from picoclaw.tools.base import Tool, SafetyLevel

if TYPE_CHECKING:
    from picoclaw.agents.manager import AgentManager
    from picoclaw.concurrency.queue import CommandQueue
    from picoclaw.spawning.manager import SpawnManager

logger = logging.getLogger(__name__)

DEFAULT_CHILD_TOOLS = frozenset([
    "read_file", "write_file", "edit_file", "list_directory",
    "fetch_url", "web_search",
])


class SessionsSpawnTool(Tool):
    def __init__(
        self,
        spawn_manager: "SpawnManager",
        agent_manager: "AgentManager",
        command_queue: "CommandQueue",
        sessions_dir: str,
        parent_tools: dict[str, Tool],
    ):
        self._spawn_manager = spawn_manager
        self._agent_manager = agent_manager
        self._command_queue = command_queue
        self._sessions_dir = Path(sessions_dir)
        self._parent_tools = parent_tools
        self.parent_session_key: str = ""

    @property
    def name(self) -> str:
        return "sessions_spawn"

    @property
    def description(self) -> str:
        return (
            "Spawn a child agent to handle a sub-task asynchronously. "
            "Returns immediately with a run_id. The child's result will be "
            "announced back to you when it completes."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "The instruction for the child agent",
                },
                "agent_id": {
                    "type": "string",
                    "description": "Which agent to spawn (defaults to current agent)",
                },
                "extra_tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Additional tool names to grant beyond safe defaults",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Hard timeout in seconds (default 300)",
                },
            },
            "required": ["task"],
        }

    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.MODERATE

    def execute(self, **kwargs) -> str:
        task = kwargs["task"]
        agent_id = kwargs.get("agent_id") or parse_agent_id(self.parent_session_key)
        extra_tools = kwargs.get("extra_tools", [])
        timeout_seconds = kwargs.get("timeout_seconds", 300)

        # Validate extra_tools
        for tool_name in extra_tools:
            if tool_name not in self._parent_tools:
                return json.dumps({
                    "status": "rejected",
                    "reason": f"Tool '{tool_name}' not available to parent agent",
                })

        # Validate limits
        try:
            record = self._spawn_manager.spawn(
                parent_session_key=self.parent_session_key,
                agent_id=agent_id,
                task=task,
                timeout_seconds=timeout_seconds,
            )
        except ValueError as e:
            return json.dumps({"status": "rejected", "reason": str(e)})

        # Build filtered tool list
        child_tool_names = set(DEFAULT_CHILD_TOOLS) | set(extra_tools)
        depth = self._spawn_manager.current_depth(record.child_session_key)
        if depth < self._spawn_manager._max_depth:
            child_tool_names.add("sessions_spawn")
        filtered_tools = [
            t for name, t in self._parent_tools.items()
            if name in child_tool_names
        ]

        # Build child work closure
        child_session_key = record.child_session_key
        run_id = record.run_id
        spawn_manager = self._spawn_manager
        agent_manager = self._agent_manager
        sessions_dir = self._sessions_dir

        def child_work():
            _run_child(
                spawn_manager=spawn_manager,
                agent_manager=agent_manager,
                sessions_dir=sessions_dir,
                child_session_key=child_session_key,
                run_id=run_id,
                agent_id=agent_id,
                task=task,
                filtered_tools=filtered_tools,
            )

        from picoclaw.concurrency.queue import LANE_SUBAGENT
        self._command_queue.enqueue(LANE_SUBAGENT, child_work)

        return json.dumps({
            "status": "accepted",
            "run_id": record.run_id,
            "child_session_key": record.child_session_key,
        })


def _run_child(
    spawn_manager: "SpawnManager",
    agent_manager: "AgentManager",
    sessions_dir: Path,
    child_session_key: str,
    run_id: str,
    agent_id: str,
    task: str,
    filtered_tools: list[Tool],
) -> None:
    """Execute child agent work on the subagent lane."""
    from picoclaw.core.loop import AgentLoop, MaxIterationsError
    from picoclaw.sessions import SessionStore

    try:
        # Isolated session store
        child_store = SessionStore(sessions_dir / "subagent")
        child_session_id = child_store.get_or_create_session(child_session_key)
        child_store.load_session(child_session_id)

        # Get agent config and provider
        agent_config = agent_manager.get_config(agent_id)
        if not agent_config:
            agent_config = agent_manager.get_config("default")
        provider = agent_manager._get_or_create_provider(agent_config)

        # Build minimal config
        child_config = copy(agent_manager._global_config)
        child_config.safety_mode = SafetyMode.YOLO
        preamble = "You are a sub-agent delegated a specific task. Complete it thoroughly, then provide your final answer."
        personality = agent_config.system_prompt() if agent_config else ""
        child_config.system_prompt = f"{preamble}\n\n{personality}" if personality else preamble

        # Create loop with no PromptBuilder
        agent_loop = AgentLoop(
            config=child_config,
            provider=provider,
            prompt_builder=None,
            agent_id=agent_id,
            channel="internal",
        )
        for tool in filtered_tools:
            agent_loop.register_tool(tool)

        # Run
        response = agent_loop.run(task, confirm_callback=lambda _: True)

        # Summary pass
        try:
            summary_messages = [
                Message(role="system", content="Summarize the work you just completed."),
                Message(
                    role="user",
                    content=(
                        f"Original task: {task}\n\n"
                        f"Your response: {response}\n\n"
                        "Summarize what you did and your final answer in 2-3 paragraphs."
                    ),
                ),
            ]
            summary_response = provider.chat(summary_messages, tools=[])
            result = summary_response.content or response
        except Exception:
            logger.warning(f"Summary pass failed for run_id={run_id}, using raw response")
            result = response

        # Persist and announce
        child_store.save_turn(agent_loop.messages)
        spawn_manager.on_complete(run_id, result)

    except MaxIterationsError:
        last_msg = ""
        if hasattr(agent_loop, "messages") and agent_loop.messages:
            for m in reversed(agent_loop.messages):
                if m.role == "assistant" and m.content:
                    last_msg = m.content
                    break
        spawn_manager.on_failed(run_id, f"Max iterations reached. Last output: {last_msg}")

    except Exception as e:
        logger.exception(f"Child agent failed for run_id={run_id}")
        spawn_manager.on_failed(run_id, f"Error: {e}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_sessions_spawn_tool.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/spawning.py tests/test_sessions_spawn_tool.py
git commit -m "feat(spawn): add SessionsSpawnTool with child work function"
```

---

## Task 7: Wire Everything in cli/main.py

**Files:**
- Modify: `picoclaw/cli/main.py:194-221`

- [ ] **Step 1: Add imports to cli/main.py**

Add after line 27 (`from picoclaw.concurrency import CommandQueue`):

```python
from picoclaw.spawning import SpawnManager, Announcer
from picoclaw.concurrency.queue import LANE_SUBAGENT
```

- [ ] **Step 2: Create SpawnManager after config**

Add after line 100 (`store = SessionStore(sessions_dir)`):

```python
    # Initialize spawn manager
    spawn_manager = SpawnManager(
        max_per_parent=config.spawn_max_per_parent,
        max_global=config.spawn_max_global,
        max_depth=config.spawn_max_depth,
    )
```

- [ ] **Step 3: Register SessionsSpawnTool after discover_tools**

Replace lines 194-195 (`discover_tools` and `get_all_tools`) with:

```python
    discover_tools(plugins_dir=config.plugins_dir)
    tools = get_all_tools()

    # Register sessions_spawn tool (class-based, not discovered by decorator system)
    from picoclaw.tools.builtin.spawning import SessionsSpawnTool
    from picoclaw.tools import registry
    spawn_tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir=str(sessions_dir),
        parent_tools={t.name: t for t in tools},
    )
    registry.register(spawn_tool)
    tools = get_all_tools()  # refresh to include spawn tool
```

- [ ] **Step 4: Wire Announcer after Gateway creation**

Add after line 205 (`gateway._router = router`):

```python
    # Wire announcer for spawn result delivery
    announcer = Announcer(gateway)
    spawn_manager.set_announcer(announcer)

    # Set subagent lane concurrency
    command_queue.set_concurrency(LANE_SUBAGENT, config.spawn_max_global)
```

- [ ] **Step 5: Run existing tests to verify no regressions**

Run: `pytest tests/ -v --ignore=tests/manual_test_e2e_api.py --ignore=tests/manual_test_complete_session.py --ignore=tests/manual_test_interactive.py --ignore=tests/manual_test_e2e_complete.py --ignore=tests/manual_test_background_output.py --ignore=tests/manual_test_terminal_output.py --ignore=tests/comprehensive_terminal_test.py --ignore=tests/error_handling_test.py --ignore=tests/quick_input_test.py --ignore=tests/manual_diagnostic_terminal.py -x`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat(spawn): wire SpawnManager, Announcer, and SessionsSpawnTool in main"
```

---

## Task 8: Integration Test

**Files:**
- Create: `tests/test_spawn_integration.py`

- [ ] **Step 1: Write integration test**

Create `tests/test_spawn_integration.py`:

```python
import json
import time
import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path

from picoclaw.core.config import Config, SafetyMode
from picoclaw.core.message import Message
from picoclaw.channels.base import InboundMessage
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.concurrency.queue import CommandQueue, LANE_SUBAGENT
from picoclaw.routing.binding import BindingTable, Binding
from picoclaw.routing.router import Router
from picoclaw.sessions import SessionStore
from picoclaw.gateway.server import Gateway
from picoclaw.spawning import SpawnManager, Announcer
from picoclaw.tools.builtin.spawning import SessionsSpawnTool


class MockProvider:
    """Mock LLM provider that returns canned responses."""
    def __init__(self, responses=None):
        self._responses = responses or ["Mock response"]
        self._call_count = 0

    def chat(self, messages, tools):
        idx = min(self._call_count, len(self._responses) - 1)
        self._call_count += 1
        return Message(role="assistant", content=self._responses[idx])

    def chat_stream(self, messages, tools):
        raise NotImplementedError


@pytest.fixture
def spawn_system(tmp_path):
    """Set up a complete spawn system with mock provider."""
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    config.safety_mode = SafetyMode.YOLO

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()

    store = SessionStore(sessions_dir)
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna"))

    # Mock provider
    mock_provider = MockProvider(["Child completed the task.", "Summary: task done."])
    agent_manager._providers["openai:gpt-4"] = mock_provider

    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))

    command_queue = CommandQueue()
    command_queue.set_concurrency(LANE_SUBAGENT, 4)

    spawn_manager = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)

    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(
            parse=MagicMock(return_value=MagicMock(handled=False))
        ),
    )

    gateway = Gateway(router, command_queue)

    announcer = Announcer(gateway)
    spawn_manager.set_announcer(announcer)

    spawn_tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir=str(sessions_dir),
        parent_tools={},
    )
    spawn_tool.parent_session_key = "agent:luna:direct:user1"

    return {
        "spawn_tool": spawn_tool,
        "spawn_manager": spawn_manager,
        "command_queue": command_queue,
        "store": store,
        "sessions_dir": sessions_dir,
        "gateway": gateway,
        "router": router,
    }


def test_spawn_creates_child_session(spawn_system):
    """Spawning should create a child session in the subagent subdirectory."""
    tool = spawn_system["spawn_tool"]
    result = json.loads(tool.execute(task="research something"))
    assert result["status"] == "accepted"

    # Wait for child to complete
    spawn_system["command_queue"].wait_for_idle(LANE_SUBAGENT, timeout=5)

    # Check child session was created
    subagent_dir = spawn_system["sessions_dir"] / "subagent"
    assert subagent_dir.exists()


def test_spawn_announces_result(spawn_system):
    """Child completion should trigger an announce via Gateway."""
    tool = spawn_system["spawn_tool"]
    gateway = spawn_system["gateway"]
    gateway.submit = MagicMock(return_value=MagicMock())

    result = json.loads(tool.execute(task="research something"))
    assert result["status"] == "accepted"

    # Wait for child to complete
    spawn_system["command_queue"].wait_for_idle(LANE_SUBAGENT, timeout=5)

    # Verify gateway.submit was called with announce message
    assert gateway.submit.called
    announce_msg = gateway.submit.call_args[0][0]
    assert announce_msg.channel == "internal"
    assert announce_msg.target_session_key == "agent:luna:direct:user1"
    assert "completed" in announce_msg.text


def test_spawn_respects_per_parent_limit(spawn_system):
    """Should reject spawn when per-parent limit is reached."""
    tool = spawn_system["spawn_tool"]
    tool._spawn_manager = SpawnManager(max_per_parent=1, max_global=8, max_depth=2)
    announcer = MagicMock()
    tool._spawn_manager.set_announcer(announcer)

    # First spawn succeeds
    r1 = json.loads(tool.execute(task="task1"))
    assert r1["status"] == "accepted"

    # Second spawn rejected
    r2 = json.loads(tool.execute(task="task2"))
    assert r2["status"] == "rejected"


def test_spawn_hierarchical_session_key(spawn_system):
    """Child session key should be hierarchical."""
    tool = spawn_system["spawn_tool"]
    result = json.loads(tool.execute(task="research"))
    assert result["child_session_key"].startswith("agent:luna:direct:user1:subagent:")
```

- [ ] **Step 2: Run integration tests**

Run: `pytest tests/test_spawn_integration.py -v`
Expected: ALL PASS

- [ ] **Step 3: Run full test suite to verify no regressions**

Run: `pytest tests/ -v --ignore=tests/manual_test_e2e_api.py --ignore=tests/manual_test_complete_session.py --ignore=tests/manual_test_interactive.py --ignore=tests/manual_test_e2e_complete.py --ignore=tests/manual_test_background_output.py --ignore=tests/manual_test_terminal_output.py --ignore=tests/comprehensive_terminal_test.py --ignore=tests/error_handling_test.py --ignore=tests/quick_input_test.py --ignore=tests/manual_diagnostic_terminal.py -x`
Expected: ALL PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_spawn_integration.py
git commit -m "test(spawn): add integration test for full spawn→announce cycle"
```
