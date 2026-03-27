# Concurrency System Design

> Named lanes serialize the chaos.

## Overview

Replace the current single `threading.Lock` (`lane_lock`) with a named-lane concurrency system based on claw0's Section 10. Each lane is an independent FIFO queue with configurable concurrency, generation tracking for restart safety, and Future-based results for async patterns.

## Requirements

1. **Named lanes** — Independent queues for `main`, `cron`, `heartbeat`, and custom lanes
2. **Max concurrency** — Each lane caps simultaneous tasks (default 1 = serial)
3. **Future-based results** — `enqueue()` returns `concurrent.futures.Future`
4. **Generation tracking** — Stale tasks from before restart don't re-pump the queue
5. **Skip-if-busy** — Heartbeat/cron check lane stats and skip if already active
6. **Thread-per-task** — Each dequeued task runs in a fresh daemon thread
7. **Full observability** — `/lanes`, `/queue`, `/enqueue`, `/concurrency`, `/generation`, `/reset`

## Architecture

```
    Incoming Work
        |
    CommandQueue.enqueue(lane, fn)
        |
    +---v---+    +--------+    +-----------+
    | main  |    |  cron  |    | heartbeat |
    | max=1 |    | max=1  |    |   max=1   |
    | FIFO  |    | FIFO   |    |   FIFO    |
    +---+---+    +---+----+    +-----+-----+
        |            |              |
    [active]     [active]       [active]
        |            |              |
    _task_done   _task_done     _task_done
        |            |              |
    _pump()      _pump()        _pump()
    (dequeue     (dequeue       (dequeue
     next if      next if        next if
     active<max)  active<max)    active<max)
```

## Components

### LaneQueue

The fundamental building block — a named FIFO queue with concurrency control.

```python
class LaneQueue:
    def __init__(self, name: str, max_concurrency: int = 1):
        self.name = name
        self.max_concurrency = max(1, max_concurrency)
        self._deque: deque[tuple[Callable, Future, int]] = deque()
        self._condition = threading.Condition()
        self._active_count = 0
        self._generation = 0

    def enqueue(self, fn: Callable, generation: int | None = None) -> Future:
        """Add task to queue, return Future for result.
        
        If generation is None, uses current lane generation.
        """
        future = Future()
        with self._condition:
            gen = generation if generation is not None else self._generation
            self._deque.append((fn, future, gen))
            self._pump()
        return future

    def _pump(self):
        """Start tasks while active < max_concurrency.
        
        Called under self._condition lock.
        """
        while self._active_count < self.max_concurrency and self._deque:
            fn, future, gen = self._deque.popleft()
            self._active_count += 1
            Thread(target=self._run_task, args=(fn, future, gen), daemon=True).start()

    def _run_task(self, fn: Callable, future: Future, gen: int):
        """Execute task in worker thread, handle exceptions."""
        try:
            result = fn()
            future.set_result(result)
        except Exception as e:
            future.set_exception(e)
        finally:
            self._task_done(gen)

    def _task_done(self, gen: int):
        """Decrement active count, re-pump only if generation matches.
        
        Stale tasks (gen != current generation) complete silently without
        pumping the queue, preventing zombie tasks from draining work
        after a restart.
        """
        with self._condition:
            self._active_count -= 1
            if gen == self._generation:
                self._pump()
            self._condition.notify_all()

    def stats(self) -> dict:
        """Return consistent snapshot of lane state.
        
        Acquires _condition lock for thread-safe read.
        """
        with self._condition:
            return {
                "name": self.name,
                "active": self._active_count,
                "queued": len(self._deque),
                "max": self.max_concurrency,
                "generation": self._generation,
            }
```

Key behaviors:
- `threading.Condition` enables efficient `wait_for_idle()` without polling
- Generation counter makes stale tasks harmless after restart
- `_pump()` is self-driving — no external scheduler needed
- `Future` enables both blocking (`result()`) and callback patterns
- Exception handling ensures `_task_done()` always runs (no deadlock)
- `stats()` acquires lock for consistent snapshot

### CommandQueue

The dispatcher that manages named lanes.

```python
LANE_MAIN = "main"
LANE_CRON = "cron"
LANE_HEARTBEAT = "heartbeat"

class CommandQueue:
    def __init__(self):
        self._lanes: dict[str, LaneQueue] = {}
        self._lock = threading.Lock()

    def get_or_create_lane(self, name: str, max_concurrency: int = 1) -> LaneQueue:
        """Get existing lane or create new one lazily."""
        with self._lock:
            if name not in self._lanes:
                self._lanes[name] = LaneQueue(name, max_concurrency)
            return self._lanes[name]

    def enqueue(self, lane_name: str, fn: Callable) -> Future:
        """Enqueue work into a named lane, return Future."""
        lane = self.get_or_create_lane(lane_name)
        return lane.enqueue(fn)

    def set_concurrency(self, lane_name: str, max_concurrency: int) -> None:
        """Change max_concurrency for a lane.
        
        Takes effect immediately for new task starts. Currently running
        tasks are not affected — they complete normally.
        """
        lane = self.get_or_create_lane(lane_name)
        with lane._condition:
            lane.max_concurrency = max(1, max_concurrency)
            lane._pump()  # may start more tasks if limit increased

    def reset_all(self) -> None:
        """Increment generation on all lanes (restart recovery)."""
        with self._lock:
            for lane in self._lanes.values():
                with lane._condition:
                    lane._generation += 1

    def wait_for_idle(self, lane_name: str, timeout: float | None = None) -> bool:
        """Block until lane has no active or queued tasks.
        
        Returns True if idle, False if timeout expired.
        """
        lane = self.get_or_create_lane(lane_name)
        with lane._condition:
            return lane._condition.wait_for(
                lambda: lane._active_count == 0 and len(lane._deque) == 0,
                timeout=timeout
            )

    def all_stats(self) -> list[dict]:
        """Get stats for all lanes."""
        with self._lock:
            return [lane.stats() for lane in self._lanes.values()]
```

Key behaviors:
- Lanes created lazily on first use
- `reset_all()` increments all generations for restart safety
- `wait_for_idle()` uses `Condition.wait_for()` — efficient, no polling
- Thread-safe access to lane dict via `_lock`
- `set_concurrency()` affects new tasks only, not running ones

## Integration Points

### Gateway

The existing Gateway uses an async queue with `asyncio.Semaphore`. We simplify this by removing the async layer — `CommandQueue` handles concurrency, and the Gateway becomes a thin wrapper.

```python
class Gateway:
    def __init__(self, router: "Router", command_queue: "CommandQueue"):
        self._router = router
        self._command_queue = command_queue  # replaces lane_lock and async queue
        self._channels: dict[str, Channel] = {}
        self._delivery_queue = None

    def submit(self, message: InboundMessage) -> Future:
        """Submit message, return Future for response.
        
        The Future can be:
        - Blocked on with future.result() (CLI)
        - Used with add_done_callback() (async channels)
        """
        def do_route():
            response = self._router.route(message)
            # Handle delivery if configured
            channel, peer_id = self._resolve_output(message)
            if channel and self._delivery_queue:
                for chunk in chunk_message(response, channel.max_message_length):
                    self._delivery_queue.enqueue(channel.name, peer_id, chunk)
            return response
        
        return self._command_queue.enqueue(LANE_MAIN, do_route)

    # Remove: _process_queue(), _handle_inbound(), _route_with_lock()
    # Keep: register_channel(), get_channel(), set_delivery_queue()
```

**Key changes:**
- Remove `_lane_lock`, `_queue`, `_semaphore`, `_loop`, `_thread`
- Remove async `_process_queue()` and `_handle_inbound()`
- `submit()` returns `Future` directly from `CommandQueue`
- Delivery handling moves into the enqueued function

### HeartbeatService

```python
class HeartbeatService:
    def __init__(self, command_queue: CommandQueue, ...):
        self.command_queue = command_queue  # replaces lane_lock

    def _execute(self) -> None:
        """Check if lane is busy, skip if so, otherwise enqueue heartbeat.
        
        Note: There's a small TOCTOU window between stats check and enqueue.
        This is acceptable — occasional double-enqueue is harmless since
        heartbeat is idempotent and max_concurrency=1 serializes execution.
        """
        lane = self.command_queue.get_or_create_lane(LANE_HEARTBEAT)
        if lane.stats()["active"] > 0 or lane.stats()["queued"] > 0:
            return  # skip if busy (no pile-up)

        future = self.command_queue.enqueue(LANE_HEARTBEAT, self._do_heartbeat)
        future.add_done_callback(self._on_done)

    def _do_heartbeat(self) -> str:
        """Execute heartbeat logic, return content."""
        heartbeat_path = self.base_dir / "HEARTBEAT.md"
        user_instruction = heartbeat_path.read_text(encoding="utf-8").strip()
        # ... build messages, call provider ...
        return content

    def _on_done(self, future: Future):
        """Handle heartbeat completion, deliver output if needed."""
        try:
            content = future.result()
            if content and content != "HEARTBEAT_OK" and content != self._last_output:
                self._last_output = content
                if self._delivery_queue:
                    self._delivery_queue.enqueue(self.channel, "system", content)
        except Exception as e:
            logger.error("Heartbeat failed: %s", e)
        finally:
            self.last_run_at = time.time()
```

### CronService

```python
class CronService:
    def __init__(self, command_queue: CommandQueue, ...):
        self.command_queue = command_queue  # replaces lane_lock

    def _run_job(self, job: CronJob) -> None:
        """Check if lane is busy, skip if so, otherwise enqueue job."""
        lane = self.command_queue.get_or_create_lane(LANE_CRON)
        if lane.stats()["active"] > 0 or lane.stats()["queued"] > 0:
            return  # skip if busy

        def do_job():
            message = InboundMessage(
                text=job.payload.get("message", ""),
                sender_id="system",
                channel="cron",
                account_id="system",
                peer_id="system",
                raw={"job_id": job.id, "agent_id": job.payload.get("agent_id", "default")},
            )
            return self.gateway._router.route(message)

        future = self.command_queue.enqueue(LANE_CRON, do_job)
        future.add_done_callback(lambda f: self._on_job_done(f, job))

    def _on_job_done(self, future: Future, job: CronJob):
        """Handle job completion, update state, deliver output."""
        try:
            response = future.result()
            if self._delivery_queue and response:
                self._delivery_queue.enqueue("cron", "system", response)
            job.consecutive_errors = 0
            self._log_run(job.id, "ok")
        except Exception as e:
            job.consecutive_errors += 1
            self._log_run(job.id, "error", error=str(e))
            if job.consecutive_errors >= 5:
                job.enabled = False
        finally:
            if job.schedule_kind == "at":
                job.enabled = False
            else:
                job.next_run = self._compute_next(job, time.time())
```

### CLI

```python
# User input returns Future, CLI blocks on it
future = gateway.submit(message)
try:
    response = future.result()  # blocking wait
    console.print(response)
except Exception as e:
    console.print(f"[red]Error: {e}[/red]")
```

## Observability Commands

| Command | Description |
|---------|-------------|
| `/lanes` | Show all lanes: name, active count, queued, max, generation |
| `/queue` | Show pending task count per lane (not task details) |
| `/enqueue <lane> <msg>` | Manually enqueue work into a lane |
| `/concurrency <lane> <n>` | Set max concurrency for a lane |
| `/generation` | Show generation counters for all lanes |
| `/reset` | Increment all generations (restart recovery) |

**Note:** `/queue` shows counts only, not task details. Tasks are stored as `(Callable, Future, int)` tuples — displaying callable details is not practical.

## File Structure

### New Files

```
picoclaw/concurrency/
├── __init__.py          # exports LaneQueue, CommandQueue, LANE_*
├── lane.py              # LaneQueue class
└── queue.py             # CommandQueue class, lane constants
```

### Modified Files

| File | Changes |
|------|---------|
| `picoclaw/cli/main.py` | Replace `lane_lock` with `CommandQueue`, update startup |
| `picoclaw/gateway/server.py` | Accept `CommandQueue`, return `Future` from `submit()` |
| `picoclaw/scheduling/heartbeat.py` | Use `CommandQueue`, skip-if-busy pattern |
| `picoclaw/scheduling/cron.py` | Use `CommandQueue`, skip-if-busy pattern |
| `picoclaw/sessions/commands.py` | Add 6 new slash commands, accept `command_queue` |

## Testing Strategy

### Unit Tests

```python
# test_lane_queue.py
- test_enqueue_returns_future
- test_future_receives_result
- test_future_receives_exception
- test_max_concurrency_respected
- test_generation_skips_stale_pump
- test_stats_accurate_under_lock
- test_stats_consistent_snapshot

# test_command_queue.py
- test_lazy_lane_creation
- test_enqueue_to_named_lane
- test_reset_all_increments_generations
- test_wait_for_idle_blocks
- test_wait_for_idle_timeout_returns_false
- test_set_concurrency_updates_lane
- test_set_concurrency_affects_new_tasks_only
```

### Integration Tests

```python
# test_concurrency_integration.py
- test_gateway_submit_returns_future
- test_heartbeat_skips_when_busy
- test_cron_skips_when_busy
- test_user_messages_serialize_in_main_lane
- test_concurrent_enqueue_stress
- test_exception_propagates_to_future
```

### Stress Tests

```python
# test_concurrency_stress.py
- test_100_concurrent_enqueues
- test_rapid_reset_during_execution
- test_mixed_lanes_concurrent_load
```

## Migration Notes

1. Remove `lane_lock` from `main.py` — replaced by `CommandQueue`
2. Update all services to accept `command_queue` instead of `lane_lock`
3. Update existing tests that mock `lane_lock`
4. The `/lanes` command replaces the old `/lanes` command (which showed lock status)
5. Remove Gateway's async queue processing (`_process_queue`, `_handle_inbound`)
6. Gateway's `start()` and `stop()` methods simplified (no background thread needed)

## Design Decisions

### TOCTOU in Skip-if-Busy

The pattern `if lane.stats()["active"] > 0: return` followed by `enqueue()` has a small race window. We accept this because:
1. Heartbeat/cron are idempotent — double execution is harmless
2. `max_concurrency=1` serializes execution anyway
3. The alternative (atomic `try_enqueue_if_idle()`) adds complexity for minimal benefit

### Removing Gateway's Async Layer

The existing Gateway uses `asyncio.Semaphore` and `run_in_executor()`. We remove this because:
1. `CommandQueue` already handles concurrency
2. Simpler code with fewer moving parts
3. `Future` provides the async interface channels need

### Generation as Integer

Generation is a simple integer counter. Integer overflow is not a concern:
- Python integers have arbitrary precision
- Even at 1M resets/second, overflow would take millions of years
