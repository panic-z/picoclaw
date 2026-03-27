"""Scheduling tool — gives the LLM agent control over heartbeat and cron."""

import re
from typing import TYPE_CHECKING

from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel

if TYPE_CHECKING:
    from picoclaw.scheduling.heartbeat import HeartbeatService
    from picoclaw.scheduling.cron import CronService
    from picoclaw.core.config import Config

_controller: "SchedulingController | None" = None

MAX_AGENT_JOBS = 20
MIN_INTERVAL_SECONDS = 10


def _validate_cron_expr(expr: str) -> str | None:
    """Validate a cron expression. Returns error string or None if valid."""
    from croniter import croniter
    if not croniter.is_valid(expr):
        return f"Invalid cron expression: '{expr}'"
    from datetime import datetime
    try:
        now = datetime.now()
        c = croniter(expr, now)
        next1 = c.get_next(datetime)
        next2 = c.get_next(datetime)
        gap = (next2 - next1).total_seconds()
        if gap < MIN_INTERVAL_SECONDS:
            return f"Cron expression fires every {gap:.0f}s, minimum is {MIN_INTERVAL_SECONDS}s."
    except Exception as e:
        return f"Cron expression error: {e}"
    return None


def parse_schedule(schedule_str: str) -> tuple[str, dict]:
    """Parse a human-friendly schedule string into (kind, config).

    Formats:
        "every 30s" / "every 5m" / "every 2h"  -> ("every", {"every_seconds": N})
        "at 2026-03-25T14:00"                   -> ("at", {"at": "..."})
        "0 */2 * * *"                           -> ("cron", {"expr": "..."})
    """
    s = schedule_str.strip()
    if not s:
        raise ValueError("Schedule string cannot be empty")

    # "every Ns/Nm/Nh"
    m = re.match(r"^every\s+(\d+)([smh])$", s, re.IGNORECASE)
    if m:
        amount = int(m.group(1))
        unit = m.group(2).lower()
        multiplier = {"s": 1, "m": 60, "h": 3600}[unit]
        return "every", {"every_seconds": amount * multiplier}

    # "at <ISO datetime>"
    if s.lower().startswith("at "):
        dt_str = s[3:].strip()
        try:
            from datetime import datetime as _dt
            _dt.fromisoformat(dt_str)
        except ValueError:
            raise ValueError(f"Invalid ISO datetime '{dt_str}'. Expected format: 'at YYYY-MM-DDTHH:MM'")
        return "at", {"at": dt_str}

    # Assume cron expression (5 fields)
    parts = s.split()
    if len(parts) == 5:
        return "cron", {"expr": s}

    raise ValueError(f"Unrecognized schedule format: {schedule_str}")


class SchedulingController:
    """Dispatches scheduling actions to HeartbeatService and CronService."""

    def __init__(
        self,
        heartbeat_service: "HeartbeatService",
        cron_service: "CronService",
        config: "Config",
    ):
        self._hb = heartbeat_service
        self._cron = cron_service
        self._config = config

    def dispatch(self, action: str, params: dict) -> str:
        handler = {
            "heartbeat_status": self._heartbeat_status,
            "set_heartbeat": self._set_heartbeat,
            "trigger_heartbeat": self._trigger_heartbeat,
            "list_jobs": self._list_jobs,
            "create_job": self._create_job,
            "update_job": self._update_job,
            "enable_job": self._enable_job,
            "disable_job": self._disable_job,
            "delete_job": self._delete_job,
        }.get(action)

        if handler is None:
            valid = "heartbeat_status, set_heartbeat, trigger_heartbeat, list_jobs, create_job, update_job, enable_job, disable_job, delete_job"
            return f"Error: Unknown action '{action}'. Valid actions: {valid}"

        try:
            return handler(params)
        except Exception as e:
            return f"Error: {e}"

    def _heartbeat_status(self, params: dict) -> str:
        status = self._hb.get_status()
        instruction = status["instruction"]
        preview = (instruction[:100] + "...") if len(instruction) > 100 else instruction
        last_run = status["last_run_at"]
        if last_run == 0:
            last_str = "never"
        else:
            from datetime import datetime as _dt
            last_str = _dt.fromtimestamp(last_run).strftime("%Y-%m-%dT%H:%M:%S")
        s, e = status["active_hours"]
        return (
            f"running: {status['running']}\n"
            f"last_run: {last_str}\n"
            f"interval: {status['interval']}s\n"
            f"active_hours: {s}:00-{e}:00\n"
            f"instruction: {preview or '(empty)'}"
        )

    def _set_heartbeat(self, params: dict) -> str:
        changes = []
        if "interval" in params:
            self._hb.set_interval(params["interval"])
            changes.append(f"interval={params['interval']}s")
        if "active_hours" in params:
            self._hb.set_active_hours(params["active_hours"])
            changes.append(f"active_hours={params['active_hours']}")
        if "instruction" in params:
            self._hb.set_instruction(params["instruction"])
            changes.append("instruction updated")
        if not changes:
            return "Error: No parameters provided. Use interval, active_hours, or instruction."
        return f"Heartbeat updated: {', '.join(changes)}"

    def _trigger_heartbeat(self, params: dict) -> str:
        return self._hb.trigger()

    def _list_jobs(self, params: dict) -> str:
        jobs = self._cron.get_jobs()
        if not jobs:
            return "No cron jobs configured."
        lines = []
        for j in jobs:
            status = "enabled" if j.enabled else "disabled"
            from datetime import datetime as _dt
            if j.next_run > 0:
                next_str = _dt.fromtimestamp(j.next_run).strftime("%Y-%m-%dT%H:%M:%S")
            else:
                next_str = "not scheduled"
            sched_detail = j.schedule_config.get("expr") or j.schedule_config.get("every_seconds") or j.schedule_config.get("at", "?")
            lines.append(
                f"- {j.id} ({j.name}) [{status}] "
                f"schedule={j.schedule_kind}:{sched_detail} "
                f"next={next_str} source={j.source} errors={j.consecutive_errors}"
            )
        return "\n".join(lines)

    def _create_job(self, params: dict) -> str:
        name = params.get("name")
        schedule_str = params.get("schedule")
        message = params.get("message")

        if not name:
            return "Error: 'name' is required."
        if not schedule_str:
            return "Error: 'schedule' is required."
        if not message:
            return "Error: 'message' is required."

        if self._cron.count_agent_jobs() >= MAX_AGENT_JOBS:
            return f"Error: Maximum of {MAX_AGENT_JOBS} agent-created jobs reached."

        existing = self._cron.get_jobs()
        if any(j.name == name for j in existing):
            return f"Error: A cron job named '{name}' already exists. Delete it first with delete_job."

        kind, config = parse_schedule(schedule_str)

        if kind == "every" and config.get("every_seconds", 0) < MIN_INTERVAL_SECONDS:
            return f"Error: Minimum interval is {MIN_INTERVAL_SECONDS} seconds."

        if kind == "cron":
            err = _validate_cron_expr(config["expr"])
            if err:
                return f"Error: {err}"

        job = self._cron.add_job({
            "name": name,
            "schedule_kind": kind,
            "schedule_config": config,
            "payload": {"message": message},
            "source": "agent",
        })
        return f"Created job '{job.name}' (id={job.id}, schedule={schedule_str})"

    def _update_job(self, params: dict) -> str:
        job_id = params.get("job_id")
        if not job_id:
            return "Error: 'job_id' is required."

        known_params = {"job_id", "name", "message", "schedule"}
        unknown = set(params.keys()) - known_params
        if unknown:
            return f"Error: Unknown parameter(s): {', '.join(sorted(unknown))}. Valid: name, message, schedule."

        updates = {}
        if "name" in params:
            updates["name"] = params["name"]
        if "message" in params:
            # Merge into existing payload to preserve other keys (e.g. agent_id)
            existing_job = self._cron.get_job(job_id)
            existing_payload = dict(existing_job.payload) if existing_job else {}
            existing_payload["message"] = params["message"]
            updates["payload"] = existing_payload
        if "schedule" in params:
            kind, config = parse_schedule(params["schedule"])
            if kind == "every" and config.get("every_seconds", 0) < MIN_INTERVAL_SECONDS:
                return f"Error: Minimum interval is {MIN_INTERVAL_SECONDS} seconds."
            if kind == "cron":
                err = _validate_cron_expr(config["expr"])
                if err:
                    return f"Error: {err}"
            updates["schedule_kind"] = kind
            updates["schedule_config"] = config

        if not updates:
            return "Error: No update parameters provided."

        self._cron.update_job(job_id, **updates)
        return f"Job {job_id} updated: {', '.join(updates.keys())}"

    def _enable_job(self, params: dict) -> str:
        job_id = params.get("job_id")
        if not job_id:
            return "Error: 'job_id' is required."
        if self._cron.enable_job(job_id):
            return f"Job {job_id} enabled."
        return f"Error: Job '{job_id}' not found."

    def _disable_job(self, params: dict) -> str:
        job_id = params.get("job_id")
        if not job_id:
            return "Error: 'job_id' is required."
        if self._cron.disable_job(job_id):
            return f"Job {job_id} disabled."
        return f"Error: Job '{job_id}' not found."

    def _delete_job(self, params: dict) -> str:
        job_id = params.get("job_id")
        if not job_id:
            return "Error: 'job_id' is required."
        if self._cron.remove_job(job_id):
            return f"Job {job_id} deleted."
        return f"Error: Job '{job_id}' not found."


def init_scheduling(
    heartbeat_service: "HeartbeatService",
    cron_service: "CronService",
    config: "Config",
) -> None:
    """Wire live service instances into the scheduling tool. Call at startup."""
    global _controller
    _controller = SchedulingController(heartbeat_service, cron_service, config)


_SCHEDULING_DESCRIPTION = """\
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
      Cron job changes persist (written to cron.yaml)."""


@tool(safety=SafetyLevel.MODERATE)
def scheduling(action: str, params: dict | None = None) -> str:
    """Manage your heartbeat and cron scheduling."""
    if _controller is None:
        return "Error: Scheduling not initialized. Call init_scheduling() at startup."
    return _controller.dispatch(action, params or {})


# Override the single-line description with the full LLM-facing description.
# The @tool decorator only captures the first line of the docstring.
scheduling._description = _SCHEDULING_DESCRIPTION
