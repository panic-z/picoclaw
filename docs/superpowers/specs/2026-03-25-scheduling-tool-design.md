# Scheduling Tool Design

**Date:** 2026-03-25
**Status:** Draft

## Problem

PicoClaw's heartbeat and cron services run autonomously in the background, but the LLM agent has no way to perceive or control them. Users can interact via CLI slash commands (`/heartbeat`, `/trigger`, `/cron`), but the agent itself is blind to its own scheduling infrastructure.

## Goal

Give the agent full read/write control over its heartbeat and cron scheduling through a single LLM tool call, using the existing `@tool` decorator and registry system.

## Design Decisions

- **Single tool** (`scheduling`) with action-based dispatch — keeps the agent's tool list lean and mirrors the existing slash-command grouping pattern.
- **LLM tool calls** — uses the existing tool infrastructure (`@tool` decorator, registry, safety levels). No special message syntax.
- **Safety level: MODERATE** — all invocations require user confirmation in NORMAL mode. This is a known tradeoff of the single-tool approach; reads and writes share the same safety level. Acceptable because scheduling introspection is infrequent.
- **Free-text message only** for cron job payloads — no agent_id or channel targeting. Jobs route through the default agent to the default output channel.
- **Agent can rewrite HEARTBEAT.md** — full control over its own heartbeat instruction.
- **`params` is an unstructured dict** — the `@tool` decorator will generate an opaque schema for `dict | None`. The `SchedulingController.dispatch()` method must strictly validate all param keys and types per action. The LLM-facing tool description serves as the primary schema guidance. This is a known tradeoff of the single-tool approach.

## Tool Interface

### Actions

| Action | Parameters | Returns |
|--------|-----------|---------|
| `heartbeat_status` | *(none)* | running, last_run, interval, active_hours, instruction preview |
| `set_heartbeat` | `interval?`, `active_hours?`, `instruction?` | confirmation of what changed |
| `trigger_heartbeat` | *(none)* | confirmation that heartbeat was enqueued (async — result delivered separately) |
| `list_jobs` | *(none)* | all cron jobs with status, schedule, next_run |
| `create_job` | `name`, `schedule`, `message` | created job ID + confirmation |
| `update_job` | `job_id`, `schedule?`, `message?`, `name?` | confirmation of what changed |
| `enable_job` | `job_id` | confirmation |
| `disable_job` | `job_id` | confirmation |
| `delete_job` | `job_id` | confirmation |

### Schedule Format

Flexible string parsing in `SchedulingController` (not in `CronService`) for `create_job` and `update_job`:

- `"every 30s"`, `"every 5m"`, `"every 2h"` → `schedule_kind: "every"`, `every_seconds: N`
- `"at 2026-03-25T14:00:00"` → `schedule_kind: "at"`, `at: "ISO string"`
- `"0 */2 * * *"` (cron expression) → `schedule_kind: "cron"`, `expr: "expression"`

### Job ID Generation

Agent-created jobs get slugified, human-readable IDs: `agent-<slugified-name>-<4-char-hex>`. Example: `agent-check-deploy-a3f1`. Short enough for the agent to reference in subsequent calls.

### Error Format

All errors returned as `"Error: <message>"` strings, consistent with existing tools (e.g., shell.py). The agent can reliably detect failures by checking the prefix.

### Tool Description (LLM-facing)

```
Manage your heartbeat and cron scheduling.

Actions:
  heartbeat_status          — Check heartbeat state (running, interval, hours, instruction)
  set_heartbeat             — Modify interval, active_hours, and/or instruction
  trigger_heartbeat         — Enqueue immediate heartbeat execution (result delivered async)
  list_jobs                 — List all cron jobs with status and schedule
  create_job                — Create a new cron job (max 20 agent jobs, min 10s interval)
  update_job                — Modify an existing job's schedule, message, or name
  enable_job / disable_job  — Toggle a job on/off
  delete_job                — Remove a job permanently

Params (passed as dict):
  set_heartbeat:   {interval?: int(secs), active_hours?: "H-H", instruction?: str}
  create_job:      {name: str, schedule: str, message: str}
  update_job:      {job_id: str, schedule?: str, message?: str, name?: str}
  enable/disable/delete_job: {job_id: str}

Schedule formats: "every 30s", "every 5m", "every 2h", "at 2026-03-25T14:00", "0 */2 * * *"

Note: heartbeat interval/active_hours changes are session-only and revert on restart.
      Heartbeat instruction changes persist (written to HEARTBEAT.md).
      Cron job changes persist (written to cron.yaml).
```

## Guardrails

All limits are hard-enforced by the tool. Violations return `"Error: <message>"` to the agent.

| Guardrail | Limit | Rationale |
|-----------|-------|-----------|
| Max dynamic jobs | 20 | Prevents runaway job creation. Only counts `source: "agent"` jobs. |
| Min interval | 10 seconds | Applies to `every` schedules, cron expressions, and heartbeat interval. |
| Job name required | mandatory on `create_job` | Traceability — agent must name what it creates. |
| No agent_id/channel | not exposed | Simplicity — jobs use default agent and output channel. |

## Persistence

### Heartbeat

- **`instruction`** — persisted by overwriting `.picoclaw/HEARTBEAT.md`. Survives restarts.
- **`interval` and `active_hours`** — session-only (modify the live `HeartbeatService` instance). Revert to config values on restart. This is a v1 limitation; the agent is told about it in the tool description.

### Cron Jobs

All jobs (user-authored and agent-created) are persisted to `cron.yaml` via `_save_jobs()`.

**YAML format for agent-created jobs:**

```yaml
jobs:
  - id: agent-check-deploy-a3f1
    name: Check deploy status
    enabled: true
    source: agent          # distinguishes from user-authored jobs
    schedule:
      kind: every
      every_seconds: 300
    payload:
      message: "Check if the deploy succeeded"
```

**Round-trip strategy:** `_save_jobs()` serializes ALL jobs (user + agent) from the in-memory state. This means user YAML comments and formatting are not preserved after the first agent mutation. This is acceptable — `cron.yaml` is a machine-managed config file, not a hand-edited document. Users who want comments should use a separate documentation file.

**`load_jobs()` update:** Must be updated to read the `source` field from YAML, defaulting to `"user"` for backward compatibility with existing job definitions.

### Runtime-only fields

`CronJob.consecutive_errors` and `CronJob.next_run` are NOT persisted. They are recomputed on load.

## Architecture

### New File: `picoclaw/tools/builtin/scheduling.py`

Contains:

- **`SchedulingController`** — holds references to `HeartbeatService`, `CronService`, and `Config`. Dispatches actions, enforces guardrails, validates params strictly, parses schedule strings, formats responses.
- **`init_scheduling(heartbeat_service, cron_service, config)`** — module-level function called at startup to wire live service instances into the controller.
- **`scheduling(action, params)` tool function** — decorated with `@tool(safety=SafetyLevel.MODERATE)`, delegates to the controller.

```python
_controller: SchedulingController | None = None

def init_scheduling(heartbeat_service, cron_service, config):
    global _controller
    _controller = SchedulingController(heartbeat_service, cron_service, config)

@tool(safety=SafetyLevel.MODERATE)
def scheduling(action: str, params: dict | None = None) -> str:
    """Manage your heartbeat and cron scheduling. ..."""
    return _controller.dispatch(action, params or {})
```

### Startup Wiring: `picoclaw/cli/main.py`

After creating `HeartbeatService` and `CronService`, before `discover_tools()`:

```python
from picoclaw.tools.builtin.scheduling import init_scheduling
init_scheduling(heartbeat_service, cron_service, config)
```

### Tool Registration: `picoclaw/tools/builtin/__init__.py` and `registry.py`

The `scheduling` module must be added to:
- `picoclaw/tools/builtin/__init__.py` — add `from . import scheduling`
- `picoclaw/tools/registry.py` — add `scheduling` to `_collect_builtin_tools()` import list

This ensures the `@tool` decorator's deferred registration is flushed during `discover_tools()`.

### Changes to `picoclaw/scheduling/cron.py`

New methods on `CronService`:

- `add_job(job_dict) -> CronJob` — validate, create, persist to YAML, compute next_run
- `update_job(job_id, **fields) -> CronJob` — modify fields, persist, recompute next_run
- `remove_job(job_id) -> bool` — delete from memory and YAML
- `_save_jobs()` — serialize ALL current jobs back to `cron.yaml`
- `count_agent_jobs() -> int` — count jobs where `source == "agent"`

Updated methods:

- `load_jobs()` — read `source` field from YAML, default to `"user"`

New field on `CronJob` dataclass:

- `source: str = "user"` — distinguishes agent-created jobs from user-authored ones

### Changes to `picoclaw/scheduling/heartbeat.py`

New methods on `HeartbeatService`:

- `get_status() -> dict` — returns `{running, last_run, interval, active_hours, instruction}`
- `set_interval(seconds: int)` — update with min-10s enforcement (session-only)
- `set_active_hours(hours: str)` — parse `"H-H"` string to `tuple[int, int]`, validate, update (session-only)
- `set_instruction(text: str)` — overwrite `.picoclaw/HEARTBEAT.md` (persisted)

### No Changes Required

- Tool decorator system — works as-is
- Agent loop — already handles tool calls generically
- Gateway / router — no changes
- Channel system — no changes

## File Summary

| File | Change |
|------|--------|
| `picoclaw/tools/builtin/scheduling.py` | **New** — tool + controller + init function |
| `picoclaw/tools/builtin/__init__.py` | Add `from . import scheduling` |
| `picoclaw/tools/registry.py` | Add `scheduling` to `_collect_builtin_tools()` |
| `picoclaw/cli/main.py` | Add `init_scheduling()` call at startup |
| `picoclaw/scheduling/cron.py` | Add `add_job`, `update_job`, `remove_job`, `_save_jobs`, `count_agent_jobs` methods; update `load_jobs()` to read `source`; add `source` field to `CronJob` |
| `picoclaw/scheduling/heartbeat.py` | Add `get_status`, `set_interval`, `set_active_hours`, `set_instruction` methods |
