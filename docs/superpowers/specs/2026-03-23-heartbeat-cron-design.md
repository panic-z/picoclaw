# Heartbeat & Cron Design

## Goal

Add periodic background agent turns (heartbeat) and scheduled job execution (cron) to PicoClaw, following the claw0 reference architecture with adaptations for PicoClaw's Gateway-based message routing.

## Reference

- [claw0 s07_heartbeat_cron](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s07_heartbeat_cron.md)

## Architecture Overview

Two independent background threads — HeartbeatService and CronService — share a `threading.Lock` (lane lock) with the Gateway's message processing path. User messages always acquire the lock with blocking, while heartbeat/cron acquire non-blocking and yield if the lock is held.

```
Main Lane (Gateway message processing):
    InboundMessage --> lane_lock.acquire() -------> router.route() --> response
                       (blocking: user always wins)

Heartbeat Lane (background thread, 1s poll):
    should_run()?
        |no --> sleep 1s
        |yes
    _execute():
        lane_lock.acquire(blocking=False)
            |fail --> yield (user has priority)
            |success
        build prompt from HEARTBEAT.md + SOUL.md + MEMORY.md
        run single-turn agent call (no tools, no history)
        parse: "HEARTBEAT_OK"? --> suppress
               meaningful text? --> duplicate? --> suppress
                                       |no
                                   gateway.submit() to output channel

Cron Lane (background thread, 1s tick):
    load jobs from cron.yaml --> tick() every 1s
        |
    for each job: enabled? --> due? --> _run_job()
        |
    lane_lock.acquire(blocking=False)
        |fail --> retry next tick
        |success
    submit agent turn via gateway
        |
    error? --> consecutive_errors++ --> >=5? --> auto-disable
        |ok
    consecutive_errors = 0 --> log to cron-runs.jsonl
```

## Components

### 1. Lane Lock

A `threading.Lock` shared between Gateway, HeartbeatService, and CronService.

**Rules:**
- Gateway acquires **blocking** — user messages always win
- Heartbeat acquires **non-blocking** — yields if lock is held
- Cron acquires **non-blocking** — yields if lock is held
- Only one background task (heartbeat or cron job) runs at a time

**Integration point:** The lane lock is acquired **inside** the `run_in_executor` call in `Gateway._handle_inbound()`, not in the async context. Gateway currently calls `await loop.run_in_executor(None, self._router.route, message)`. With the lane lock, this becomes a wrapper function that acquires the lock (blocking), calls `router.route()`, and releases the lock — all inside the executor thread. This avoids blocking the asyncio event loop while still providing mutual exclusion with heartbeat/cron threads.

### 2. HeartbeatService

**File:** `picoclaw/scheduling/heartbeat.py`

```python
class HeartbeatService:
    def __init__(
        self,
        lane_lock: threading.Lock,
        gateway: Gateway,
        config: Config,
        bootstrap_loader: BootstrapLoader,
        memory_store: MemoryStore,
        base_dir: Path = Path(".picoclaw"),
        interval: int = 60,
        active_hours: tuple[int, int] = (8, 22),
        channel: str = "heartbeat",
    ): ...
```

`config` is used to instantiate the LLM provider for single-turn heartbeat calls (same provider/model as the main agent system).

**Lifecycle:**
- `start()` — spawns daemon thread running `_poll_loop()`
- `stop()` — sets `_shutdown` event, thread exits gracefully
- `status() -> dict` — returns last run time, next run time, running state

**Precondition chain (`should_run() -> tuple[bool, str]`):**
1. `HEARTBEAT.md` exists in `base_dir` and is non-empty
2. `interval` seconds have elapsed since `last_run_at`
3. Current hour is within `active_hours` (supports wrap-around, e.g., `(22, 6)`)
4. Not already running (`self.running` is False)

**Execution (`_execute()`):**
1. `lane_lock.acquire(blocking=False)` — return immediately if locked
2. Set `self.running = True`
3. Read `HEARTBEAT.md` content as the user instruction
4. Build system prompt from bootstrap files (SOUL.md, MEMORY.md) via `BootstrapLoader`
5. Single-turn LLM call: instantiate a provider via `Config.provider` / `Config.model` (same as `AgentManager.create_agent_loop` does), call `provider.chat([system_message, user_message], tools=[])`. This is a direct LLM call — no Router, no session, no tools. The HeartbeatService constructor also accepts `config: Config` to obtain provider/model settings.
6. Parse response:
   - If response stripped equals `"HEARTBEAT_OK"` → suppress (nothing to report)
   - If response equals `self._last_output` → suppress (duplicate)
   - Otherwise → submit meaningful output to Gateway
7. Update `self._last_output`, `self.last_run_at`
8. Release lock in `finally` block, set `self.running = False`

**Output routing:** Meaningful output is submitted to Gateway as a synthetic `InboundMessage` with `channel="heartbeat"`, `sender_id="system"`. Gateway routes the response to the configured `output_channel`.

### 3. CronService

**File:** `picoclaw/scheduling/cron.py`

**Data model:**

```python
@dataclass
class CronJob:
    id: str
    name: str
    enabled: bool
    schedule_kind: str        # "at" | "every" | "cron"
    schedule_config: dict
    payload: dict             # {"kind": "agent_turn", "message": "...", "agent_id": "default"}
    consecutive_errors: int = 0
    next_run: float = 0.0
```

**Class:**

```python
class CronService:
    def __init__(
        self,
        lane_lock: threading.Lock,
        gateway: Gateway,
        config: Config,
        cron_path: Path = Path(".picoclaw/cron.yaml"),
    ): ...
```

**Lifecycle:**
- `start()` — loads jobs from YAML, computes initial `next_run` times, spawns daemon thread
- `stop()` — sets `_shutdown` event
- `reload()` — re-reads YAML, merges with running state (preserves `consecutive_errors`)

**Schedule types:**

| Kind | Config | Behavior |
|------|--------|----------|
| `at` | `{"at": "2026-03-25T09:00"}` | One-shot at ISO timestamp, auto-disables after firing |
| `every` | `{"every_seconds": 3600}` | Repeating interval, aligned to anchor for predictable times |
| `cron` | `{"expr": "0 9 * * *"}` | Full cron expression via `croniter` library |

**`_compute_next(job, now) -> float`:** Returns next fire timestamp based on schedule kind. For `at`, returns 0.0 if already past. For `every`, aligns to anchor. For `cron`, uses `croniter.get_next()`.

**Job execution (`_run_job(job)`):**
1. `lane_lock.acquire(blocking=False)` — skip if locked
2. Build `InboundMessage` from `payload.message` with `channel="cron"`, `sender_id="system"`
3. Include `payload.agent_id` in `raw` dict for routing
4. Submit to Gateway via `gateway.submit()`
5. On success: `consecutive_errors = 0`, compute next run
6. On error: `consecutive_errors += 1`; if `>= 5` → `job.enabled = False`
7. Log to `.picoclaw/cron-runs.jsonl`: job_id, timestamp, status, duration, error
8. Release lock in `finally` block

**Auto-disable:** After 5 consecutive errors, the job is disabled. The `/cron enable <id>` command resets `consecutive_errors` and re-enables.

### 4. YAML Configuration

**File:** `.picoclaw/cron.yaml`

```yaml
jobs:
  - id: daily-summary
    name: Daily Summary
    enabled: true
    schedule:
      kind: cron
      expr: "0 9 * * *"
    payload:
      kind: agent_turn
      message: "Generate a daily summary of recent activity."
      agent_id: default

  - id: hourly-check
    name: Hourly Health Check
    enabled: true
    schedule:
      kind: every
      every_seconds: 3600
    payload:
      kind: agent_turn
      message: "Check system health and report issues."
```

### 5. Gateway Changes

**File:** `picoclaw/gateway/server.py`

- `Gateway.__init__` accepts optional `lane_lock: threading.Lock | None = None` and `output_channel: str = "cli"`
- `Gateway.set_lane_lock(lock)` — setter for post-construction wiring
- `_handle_inbound()` — if `lane_lock` is set, the executor wrapper acquires the lock (blocking), calls `router.route()`, and releases in a `finally` block. All inside `run_in_executor`, never in the async context.
- **Output routing for synthetic channels:** After `router.route()` returns a response, `_handle_inbound` checks `message.channel`. If it is `"heartbeat"` or `"cron"`, the response is sent to `self._output_channel` (a channel name string, e.g. `"cli"`) instead of `message.channel`. The channel is looked up via `self._channels.get(self._output_channel)`. The `peer_id` for sending is `"system"` — each channel's `send()` method must handle `peer_id="system"` as "print to default output" (for CLIChannel this means printing to console; for FeishuChannel this would require a configured default chat ID, which is out of scope for now — heartbeat/cron output to Feishu is not supported in this iteration). If no output channel is registered, the response is silently dropped with a warning log.

### 6. Config Additions

**File:** `picoclaw/core/config.py`

| Field | Type | Default | Env Var |
|-------|------|---------|---------|
| `heartbeat_interval` | `int` | `60` | `PICOCLAW_HEARTBEAT_INTERVAL` |
| `heartbeat_active_hours` | `str` | `"8-22"` | `PICOCLAW_HEARTBEAT_ACTIVE_HOURS` |
| `cron_file` | `str` | `".picoclaw/cron.yaml"` | `PICOCLAW_CRON_FILE` |
| `output_channel` | `str` | `"cli"` | `PICOCLAW_OUTPUT_CHANNEL` |

`heartbeat_active_hours` is parsed as `"start-end"` (e.g., `"8-22"` → tuple `(8, 22)`).

### 7. Commands

**File:** `picoclaw/sessions/commands.py` (additions)

| Command | Description |
|---------|-------------|
| `/heartbeat` | Show heartbeat status: last run, next run, active hours, running state |
| `/trigger` | Force a heartbeat run immediately (bypasses interval and active hours checks, but still respects lane lock) |
| `/cron` | List all cron jobs with status, next run, consecutive errors |
| `/cron enable <id>` | Enable a job and reset consecutive_errors |
| `/cron disable <id>` | Disable a job |
| `/lanes` | Show lane lock status: locked, heartbeat running, cron running |

### 8. Main Startup Wiring

**File:** `picoclaw/cli/main.py`

After Gateway creation and before `gateway.start()`:

```python
lane_lock = threading.Lock()
gateway.set_lane_lock(lane_lock)

heartbeat_service = HeartbeatService(
    lane_lock=lane_lock,
    gateway=gateway,
    config=config,
    bootstrap_loader=bootstrap_loader,
    memory_store=memory_store,
    base_dir=Path(config.bootstrap_dir),
    interval=config.heartbeat_interval,
    active_hours=parse_active_hours(config.heartbeat_active_hours),
)

cron_service = CronService(
    lane_lock=lane_lock,
    gateway=gateway,
    config=config,
    cron_path=Path(config.cron_file),
)

# Start after gateway
heartbeat_service.start()
cron_service.start()

# Shutdown (in finally block)
heartbeat_service.stop()
cron_service.stop()
```

### 9. Dependencies

- `croniter` — added to project dependencies for cron expression parsing

## File Structure

| File | Action | Purpose |
|------|--------|---------|
| `picoclaw/scheduling/__init__.py` | Create | Package init, exports HeartbeatService, CronService |
| `picoclaw/scheduling/heartbeat.py` | Create | HeartbeatService implementation |
| `picoclaw/scheduling/cron.py` | Create | CronJob, CronService implementation |
| `picoclaw/gateway/server.py` | Modify | Add lane_lock support to Gateway |
| `picoclaw/core/config.py` | Modify | Add 4 new config fields |
| `picoclaw/sessions/commands.py` | Modify | Add 5 new commands |
| `picoclaw/cli/main.py` | Modify | Wire HeartbeatService and CronService |
| `tests/test_heartbeat.py` | Create | HeartbeatService tests |
| `tests/test_cron.py` | Create | CronService tests |
| `tests/test_scheduling_integration.py` | Create | Integration tests |

## Implementation Notes

- **CLIChannel event interaction:** When heartbeat/cron output arrives via `CLIChannel.send(to="system")`, it must not trigger `_response_received.set()` prematurely. The implementer should guard `send()` so that `peer_id="system"` bypasses the response event and just prints to console directly.
- **YAML-to-dataclass mapping:** YAML `schedule.kind` maps to `CronJob.schedule_kind`. Remaining keys under `schedule` (excluding `kind`) become `CronJob.schedule_config` dict.

## Testing Strategy

- **HeartbeatService:** Test `should_run()` preconditions independently, mock LLM for `_execute()`, verify HEARTBEAT_OK suppression, verify duplicate suppression, verify lane_lock yield behavior
- **CronService:** Test each schedule type's `_compute_next()`, test auto-disable after 5 errors, test YAML loading/reload, test lane_lock yield
- **Integration:** End-to-end test with mock Gateway verifying heartbeat output routes to correct channel, cron jobs fire on schedule, lane lock prevents concurrent execution
