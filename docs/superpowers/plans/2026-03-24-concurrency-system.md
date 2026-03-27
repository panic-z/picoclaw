# Concurrency System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace single `threading.Lock` with named-lane concurrency system supporting Future-based results, generation tracking, and full observability.

**Architecture:** `LaneQueue` provides per-lane FIFO with concurrency control; `CommandQueue` dispatches work to named lanes. Gateway, HeartbeatService, and CronService migrate from `lane_lock` to `CommandQueue`.

**Tech Stack:** Python threading, concurrent.futures.Future, collections.deque

---

## Task 1: LaneQueue Core

**Files:**
- Create: `picoclaw/concurrency/__init__.py`
- Create: `picoclaw/concurrency/lane.py`
- Test: `tests/test_lane_queue.py`

- [ ] **Step 1: Write test for enqueue returns Future**

```python
# tests/test_lane_queue.py
import pytest
from concurrent.futures import Future
from picoclaw.concurrency import LaneQueue

def test_enqueue_returns_future():
    lane = LaneQueue("test")
    future = lane.enqueue(lambda: "result")
    assert isinstance(future, Future)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_lane_queue.py::test_enqueue_returns_future -v`
Expected: FAIL with import error

- [ ] **Step 3: Implement LaneQueue skeleton**

```python
# picoclaw/concurrency/__init__.py
from .lane import LaneQueue

__all__ = ["LaneQueue"]
```

```python
# picoclaw/concurrency/lane.py
import threading
from collections import deque
from concurrent.futures import Future
from threading import Thread
from typing import Callable

class LaneQueue:
    def __init__(self, name: str, max_concurrency: int = 1):
        self.name = name
        self.max_concurrency = max(1, max_concurrency)
        self._deque: deque[tuple[Callable, Future, int]] = deque()
        self._condition = threading.Condition()
        self._active_count = 0
        self._generation = 0

    def enqueue(self, fn: Callable, generation: int | None = None) -> Future:
        future = Future()
        with self._condition:
            gen = generation if generation is not None else self._generation
            self._deque.append((fn, future, gen))
            self._pump()
        return future

    def _pump(self):
        while self._active_count < self.max_concurrency and self._deque:
            fn, future, gen = self._deque.popleft()
            self._active_count += 1
            Thread(target=self._run_task, args=(fn, future, gen), daemon=True).start()

    def _run_task(self, fn: Callable, future: Future, gen: int):
        try:
            result = fn()
            future.set_result(result)
        except Exception as e:
            future.set_exception(e)
        finally:
            self._task_done(gen)

    def _task_done(self, gen: int):
        with self._condition:
            self._active_count -= 1
            if gen == self._generation:
                self._pump()
            self._condition.notify_all()

    def stats(self) -> dict:
        with self._condition:
            return {
                "name": self.name,
                "active": self._active_count,
                "queued": len(self._deque),
                "max": self.max_concurrency,
                "generation": self._generation,
            }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_lane_queue.py::test_enqueue_returns_future -v`
Expected: PASS

- [ ] **Step 5: Add test for Future receives result**

```python
# tests/test_lane_queue.py (append)
def test_future_receives_result():
    lane = LaneQueue("test")
    future = lane.enqueue(lambda: "hello")
    assert future.result(timeout=2) == "hello"

def test_future_receives_exception():
    lane = LaneQueue("test")
    def raise_error():
        raise ValueError("test error")
    future = lane.enqueue(raise_error)
    with pytest.raises(ValueError, match="test error"):
        future.result(timeout=2)
```

- [ ] **Step 6: Run tests**

Run: `pytest tests/test_lane_queue.py -v`
Expected: PASS (3 tests)

- [ ] **Step 7: Add test for max_concurrency**

```python
# tests/test_lane_queue.py (append)
import time

def test_max_concurrency_respected():
    lane = LaneQueue("test", max_concurrency=2)
    started = []
    
    def slow_task(n):
        started.append(n)
        time.sleep(0.1)
        return n
    
    futures = [lane.enqueue(lambda n=i: slow_task(n)) for i in range(4)]
    time.sleep(0.05)  # let first batch start
    
    # Only 2 should have started
    assert len(started) <= 2
    
    # All should complete
    results = [f.result(timeout=2) for f in futures]
    assert sorted(results) == [0, 1, 2, 3]
```

- [ ] **Step 8: Run tests**

Run: `pytest tests/test_lane_queue.py -v`
Expected: PASS (4 tests)

- [ ] **Step 9: Add test for generation tracking**

```python
# tests/test_lane_queue.py (append)
def test_generation_skips_stale_pump():
    lane = LaneQueue("test")
    
    # Enqueue task
    future1 = lane.enqueue(lambda: "first")
    future1.result(timeout=2)
    
    # Increment generation (simulates restart)
    with lane._condition:
        lane._generation += 1
    
    # Enqueue with old generation
    future2 = lane.enqueue(lambda: "second", generation=0)
    result = future2.result(timeout=2)
    
    # Task still completes, just doesn't re-pump with stale gen
    assert result == "second"
```

- [ ] **Step 10: Run tests**

Run: `pytest tests/test_lane_queue.py -v`
Expected: PASS (5 tests)

- [ ] **Step 11: Add test for stats**

```python
# tests/test_lane_queue.py (append)
def test_stats_accurate():
    lane = LaneQueue("mytest", max_concurrency=1)
    stats = lane.stats()
    assert stats["name"] == "mytest"
    assert stats["active"] == 0
    assert stats["queued"] == 0
    assert stats["max"] == 1
    assert stats["generation"] == 0
```

- [ ] **Step 12: Run all tests and commit**

Run: `pytest tests/test_lane_queue.py -v`
Expected: PASS (6 tests)

```bash
git add picoclaw/concurrency/ tests/test_lane_queue.py
git commit -m "feat(concurrency): add LaneQueue with Future-based results"
```

---

## Task 2: CommandQueue Dispatcher

**Files:**
- Modify: `picoclaw/concurrency/__init__.py`
- Create: `picoclaw/concurrency/queue.py`
- Test: `tests/test_command_queue.py`

- [ ] **Step 1: Write test for lazy lane creation**

```python
# tests/test_command_queue.py
import pytest
from picoclaw.concurrency import CommandQueue, LaneQueue

def test_lazy_lane_creation():
    cq = CommandQueue()
    assert len(cq._lanes) == 0
    lane = cq.get_or_create_lane("test")
    assert isinstance(lane, LaneQueue)
    assert len(cq._lanes) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_command_queue.py::test_lazy_lane_creation -v`
Expected: FAIL with import error

- [ ] **Step 3: Implement CommandQueue**

```python
# picoclaw/concurrency/queue.py
import threading
from concurrent.futures import Future
from typing import Callable

from .lane import LaneQueue

LANE_MAIN = "main"
LANE_CRON = "cron"
LANE_HEARTBEAT = "heartbeat"

class CommandQueue:
    def __init__(self):
        self._lanes: dict[str, LaneQueue] = {}
        self._lock = threading.Lock()

    def get_or_create_lane(self, name: str, max_concurrency: int = 1) -> LaneQueue:
        with self._lock:
            if name not in self._lanes:
                self._lanes[name] = LaneQueue(name, max_concurrency)
            return self._lanes[name]

    def enqueue(self, lane_name: str, fn: Callable) -> Future:
        lane = self.get_or_create_lane(lane_name)
        return lane.enqueue(fn)

    def set_concurrency(self, lane_name: str, max_concurrency: int) -> None:
        lane = self.get_or_create_lane(lane_name)
        with lane._condition:
            lane.max_concurrency = max(1, max_concurrency)
            lane._pump()

    def reset_all(self) -> None:
        with self._lock:
            for lane in self._lanes.values():
                with lane._condition:
                    lane._generation += 1

    def wait_for_idle(self, lane_name: str, timeout: float | None = None) -> bool:
        lane = self.get_or_create_lane(lane_name)
        with lane._condition:
            return lane._condition.wait_for(
                lambda: lane._active_count == 0 and len(lane._deque) == 0,
                timeout=timeout
            )

    def all_stats(self) -> list[dict]:
        with self._lock:
            return [lane.stats() for lane in self._lanes.values()]
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/concurrency/__init__.py
from .lane import LaneQueue
from .queue import CommandQueue, LANE_MAIN, LANE_CRON, LANE_HEARTBEAT

__all__ = ["LaneQueue", "CommandQueue", "LANE_MAIN", "LANE_CRON", "LANE_HEARTBEAT"]
```

- [ ] **Step 5: Run test**

Run: `pytest tests/test_command_queue.py::test_lazy_lane_creation -v`
Expected: PASS

- [ ] **Step 6: Add remaining tests**

```python
# tests/test_command_queue.py (append)
def test_enqueue_to_named_lane():
    cq = CommandQueue()
    future = cq.enqueue("myqueue", lambda: 42)
    assert future.result(timeout=2) == 42
    assert "myqueue" in cq._lanes

def test_reset_all_increments_generations():
    cq = CommandQueue()
    cq.get_or_create_lane("a")
    cq.get_or_create_lane("b")
    cq.reset_all()
    assert cq._lanes["a"]._generation == 1
    assert cq._lanes["b"]._generation == 1

def test_wait_for_idle_blocks():
    cq = CommandQueue()
    cq.enqueue("test", lambda: "done")
    result = cq.wait_for_idle("test", timeout=2)
    assert result is True

def test_wait_for_idle_timeout_returns_false():
    import time
    cq = CommandQueue()
    cq.enqueue("test", lambda: time.sleep(1))
    result = cq.wait_for_idle("test", timeout=0.1)
    assert result is False

def test_set_concurrency_updates_lane():
    cq = CommandQueue()
    cq.get_or_create_lane("test", max_concurrency=1)
    cq.set_concurrency("test", 5)
    assert cq._lanes["test"].max_concurrency == 5
```

- [ ] **Step 7: Run all tests and commit**

Run: `pytest tests/test_command_queue.py -v`
Expected: PASS (6 tests)

```bash
git add picoclaw/concurrency/ tests/test_command_queue.py
git commit -m "feat(concurrency): add CommandQueue dispatcher"
```

---

## Task 3: Gateway Integration

**Files:**
- Modify: `picoclaw/gateway/server.py`
- Test: `tests/test_gateway_concurrency.py`

- [ ] **Step 1: Write integration test**

```python
# tests/test_gateway_concurrency.py
import pytest
from unittest.mock import MagicMock
from concurrent.futures import Future
from picoclaw.gateway import Gateway
from picoclaw.concurrency import CommandQueue
from picoclaw.channels.base import InboundMessage

def test_gateway_submit_returns_future():
    router = MagicMock()
    router.route.return_value = "response"
    cq = CommandQueue()
    gateway = Gateway(router, cq)
    
    msg = InboundMessage(
        text="hello", sender_id="user", channel="cli",
        account_id="acc", peer_id="peer", raw={}
    )
    future = gateway.submit(msg)
    
    assert isinstance(future, Future)
    assert future.result(timeout=2) == "response"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_gateway_concurrency.py -v`
Expected: FAIL (Gateway signature mismatch)

- [ ] **Step 3: Update Gateway**

```python
# picoclaw/gateway/server.py
# Replace the __init__ and add submit method

class Gateway:
    def __init__(self, router: "Router", command_queue: "CommandQueue" = None):
        self._router = router
        self._command_queue = command_queue
        self._channels: dict[str, Channel] = {}
        self._delivery_queue = None
        self._output_channel: str = "cli"

    def set_delivery_queue(self, queue) -> None:
        self._delivery_queue = queue

    def set_output_channel(self, channel: str) -> None:
        self._output_channel = channel

    def submit(self, message: InboundMessage) -> "Future":
        from concurrent.futures import Future
        from picoclaw.concurrency import LANE_MAIN
        
        if not self._command_queue:
            # Fallback for backward compatibility
            result = self._router.route(message)
            future = Future()
            future.set_result(result)
            return future
        
        def do_route():
            response = self._router.route(message)
            channel, peer_id = self._resolve_output(message)
            if channel and self._delivery_queue and response:
                for chunk in chunk_message(response, channel.max_message_length):
                    self._delivery_queue.enqueue(channel.name, peer_id, chunk)
            return response
        
        return self._command_queue.enqueue(LANE_MAIN, do_route)

    def _resolve_output(self, message: InboundMessage) -> tuple:
        if message.channel in ("heartbeat", "cron"):
            channel = self._channels.get(self._output_channel)
            return channel, "system"
        channel = self._channels.get(message.channel)
        return channel, message.peer_id

    # Keep: register_channel, get_channel
    # Remove: set_lane_lock, _route_with_lock, start, stop, _process_queue
```

- [ ] **Step 4: Run test**

Run: `pytest tests/test_gateway_concurrency.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/gateway/server.py tests/test_gateway_concurrency.py
git commit -m "feat(gateway): integrate CommandQueue, add submit() returning Future"
```

---

## Task 4: HeartbeatService Integration

**Files:**
- Modify: `picoclaw/scheduling/heartbeat.py`
- Test: `tests/test_heartbeat_concurrency.py`

- [ ] **Step 1: Write test for skip-when-busy**

```python
# tests/test_heartbeat_concurrency.py
import pytest
import time
from unittest.mock import MagicMock, patch
from pathlib import Path
import tempfile

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT

def test_heartbeat_skips_when_busy(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    config = MagicMock()
    config.provider = "openai"
    config.model = "gpt-4o"
    config.openai_api_key = "test"
    bootstrap = MagicMock()
    bootstrap.load.return_value = {}
    memory = MagicMock()
    
    hb_file = tmp_path / "HEARTBEAT.md"
    hb_file.write_text("Check status")
    
    svc = HeartbeatService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        bootstrap_loader=bootstrap,
        memory_store=memory,
        base_dir=tmp_path,
    )
    
    # Simulate busy lane
    lane = cq.get_or_create_lane(LANE_HEARTBEAT)
    lane._active_count = 1
    
    # Should skip
    svc._execute()
    
    # No task enqueued (still just the simulated active)
    assert lane.stats()["queued"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_heartbeat_concurrency.py -v`
Expected: FAIL (HeartbeatService signature)

- [ ] **Step 3: Update HeartbeatService**

Update `picoclaw/scheduling/heartbeat.py`:
- Replace `lane_lock` parameter with `command_queue`
- Update `_execute()` to check lane stats and use Future callback

- [ ] **Step 4: Run test**

Run: `pytest tests/test_heartbeat_concurrency.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/scheduling/heartbeat.py tests/test_heartbeat_concurrency.py
git commit -m "feat(heartbeat): migrate to CommandQueue with skip-when-busy"
```

---

## Task 5: CronService Integration

**Files:**
- Modify: `picoclaw/scheduling/cron.py`
- Test: `tests/test_cron_concurrency.py`

- [ ] **Step 1: Write test**

```python
# tests/test_cron_concurrency.py
import pytest
from unittest.mock import MagicMock
from picoclaw.scheduling.cron import CronService
from picoclaw.concurrency import CommandQueue, LANE_CRON

def test_cron_skips_when_busy(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    config = MagicMock()
    
    cron_file = tmp_path / "cron.yaml"
    cron_file.write_text("")
    
    svc = CronService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        cron_path=cron_file,
    )
    
    # Simulate busy lane
    lane = cq.get_or_create_lane(LANE_CRON)
    lane._active_count = 1
    
    # Create a mock job
    job = MagicMock()
    job.payload = {"message": "test"}
    
    # Should skip
    svc._run_job(job)
    
    assert lane.stats()["queued"] == 0
```

- [ ] **Step 2: Update CronService**

Update `picoclaw/scheduling/cron.py`:
- Replace `lane_lock` with `command_queue`
- Update `_run_job()` to check lane stats and use Future callback

- [ ] **Step 3: Run test and commit**

Run: `pytest tests/test_cron_concurrency.py -v`
Expected: PASS

```bash
git add picoclaw/scheduling/cron.py tests/test_cron_concurrency.py
git commit -m "feat(cron): migrate to CommandQueue with skip-when-busy"
```

---

## Task 6: Slash Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`
- Test: `tests/test_commands_concurrency.py`

- [ ] **Step 1: Write tests**

```python
# tests/test_commands_concurrency.py
import pytest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from picoclaw.sessions import SessionStore, CommandHandler
from picoclaw.sessions.tokens import TokenCounter
from picoclaw.sessions.guard import ContextGuard
from picoclaw.concurrency import CommandQueue

@pytest.fixture
def handler():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("openai", "gpt-4o")
        guard = ContextGuard(counter, MagicMock())
        cq = CommandQueue()
        cq.get_or_create_lane("main")
        cq.get_or_create_lane("cron")
        
        handler = CommandHandler(
            store, guard, [],
            command_queue=cq,
        )
        yield handler

def test_cmd_lanes(handler):
    result = handler.parse("/lanes")
    assert "main" in result.output
    assert "active=" in result.output

def test_cmd_generation(handler):
    result = handler.parse("/generation")
    assert "Generation counters" in result.output

def test_cmd_reset(handler):
    result = handler.parse("/reset")
    assert "incremented" in result.output
```

- [ ] **Step 2: Add commands to CommandHandler**

Add `command_queue` parameter and implement:
- `_cmd_lanes`
- `_cmd_queue`
- `_cmd_enqueue`
- `_cmd_concurrency`
- `_cmd_generation`
- `_cmd_reset`

- [ ] **Step 3: Run tests and commit**

Run: `pytest tests/test_commands_concurrency.py -v`
Expected: PASS

```bash
git add picoclaw/sessions/commands.py tests/test_commands_concurrency.py
git commit -m "feat(commands): add lane observability commands"
```

---

## Task 7: CLI Wiring

**Files:**
- Modify: `picoclaw/cli/main.py`

- [ ] **Step 1: Update main.py**

Replace `lane_lock` with `CommandQueue`:

```python
# Remove
lane_lock = threading.Lock()
gateway.set_lane_lock(lane_lock, output_channel=config.output_channel)

# Add
from picoclaw.concurrency import CommandQueue
command_queue = CommandQueue()

# Update Gateway creation
gateway = Gateway(router, command_queue)

# Update service creation
heartbeat_service = HeartbeatService(
    command_queue=command_queue,
    # ... rest unchanged
)

cron_service = CronService(
    command_queue=command_queue,
    # ... rest unchanged
)

# Update command_handler_factory
def command_handler_factory(messages, agent_id="default"):
    return CommandHandler(
        # ... existing params ...
        command_queue=command_queue,
    )
```

- [ ] **Step 2: Run existing tests**

Run: `pytest tests/ -v --ignore=tests/test_end_to_end.py`
Expected: Most pass (some may need updates)

- [ ] **Step 3: Fix any broken tests**

Update tests that mock `lane_lock` to use `CommandQueue` instead.

- [ ] **Step 4: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat(cli): wire up CommandQueue, remove lane_lock"
```

---

## Task 8: Update Existing Tests

**Files:**
- Modify: `tests/test_scheduling_integration.py`
- Modify: `tests/test_heartbeat.py`
- Modify: `tests/test_cron.py`

- [ ] **Step 1: Update test_scheduling_integration.py**

Replace `lane_lock` mocks with `CommandQueue`.

- [ ] **Step 2: Update test_heartbeat.py**

Replace `lane_lock` parameter with `command_queue`.

- [ ] **Step 3: Update test_cron.py**

Replace `lane_lock` parameter with `command_queue`.

- [ ] **Step 4: Run all tests**

Run: `pytest tests/ -v --ignore=tests/test_end_to_end.py`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/
git commit -m "test: migrate existing tests to CommandQueue"
```

---

## Task 9: Final Integration Test

- [ ] **Step 1: Run full test suite**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Manual E2E test**

```bash
picoclaw
# Test /lanes command
# Test /queue command
# Test /generation command
# Test /reset command
# Verify heartbeat still works
# Verify cron still works
```

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat(concurrency): complete named-lane concurrency system"
```
