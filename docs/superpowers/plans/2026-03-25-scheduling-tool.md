# Scheduling Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the LLM agent read/write control over heartbeat and cron via a single `scheduling` tool.

**Architecture:** A `SchedulingController` class in a new builtin tool module dispatches actions to `HeartbeatService` and `CronService` methods. New service methods handle CRUD operations. The tool is registered through the existing `@tool` decorator system.

**Tech Stack:** Python, pytest, PyYAML, croniter, existing `@tool` decorator

**Spec:** `docs/superpowers/specs/2026-03-25-scheduling-tool-design.md`

---

## File Map

| File | Role |
|------|------|
| `picoclaw/tools/builtin/scheduling.py` | **New** — `scheduling` tool, `SchedulingController`, `init_scheduling()`, schedule string parser |
| `picoclaw/tools/builtin/__init__.py` | Add `scheduling` import |
| `picoclaw/tools/registry.py` | Add `scheduling` to `_collect_builtin_tools()` |
| `picoclaw/scheduling/cron.py` | Add `source` field to `CronJob`, add `add_job`, `update_job`, `remove_job`, `_save_jobs`, `count_agent_jobs` methods, update `load_jobs` |
| `picoclaw/scheduling/heartbeat.py` | Add `get_status`, `set_interval`, `set_active_hours`, `set_instruction` methods |
| `picoclaw/cli/main.py` | Wire `init_scheduling()` at startup |
| `tests/test_scheduling_tool.py` | **New** — all tests for the scheduling tool |

---

### Task 1: Add `source` field to `CronJob` and update `load_jobs`

**Files:**
- Modify: `picoclaw/scheduling/cron.py:23-32` (CronJob dataclass)
- Modify: `picoclaw/scheduling/cron.py:76-102` (load_jobs)
- Test: `tests/test_scheduling_tool.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_scheduling_tool.py
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from picoclaw.scheduling.cron import CronJob, CronService
from picoclaw.concurrency import CommandQueue


@pytest.fixture
def cron_svc(tmp_path):
    svc = CronService(
        command_queue=CommandQueue(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=tmp_path / "cron.yaml",
    )
    return svc


class TestCronJobSource:
    def test_cronjob_default_source_is_user(self):
        job = CronJob(
            id="j1", name="J1", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "hi"},
        )
        assert job.source == "user"

    def test_cronjob_source_can_be_agent(self):
        job = CronJob(
            id="j1", name="J1", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "hi"}, source="agent",
        )
        assert job.source == "agent"

    def test_load_jobs_reads_source_field(self, cron_svc, tmp_path):
        cron_yaml = {"jobs": [{
            "id": "agent-j1", "name": "Agent Job", "enabled": True,
            "source": "agent",
            "schedule": {"kind": "every", "every_seconds": 120},
            "payload": {"message": "check"},
        }]}
        (tmp_path / "cron.yaml").write_text(yaml.dump(cron_yaml))
        cron_svc.load_jobs()
        assert cron_svc._jobs["agent-j1"].source == "agent"

    def test_load_jobs_defaults_source_to_user(self, cron_svc, tmp_path):
        cron_yaml = {"jobs": [{
            "id": "old-j1", "name": "Old Job", "enabled": True,
            "schedule": {"kind": "every", "every_seconds": 60},
            "payload": {"message": "hi"},
        }]}
        (tmp_path / "cron.yaml").write_text(yaml.dump(cron_yaml))
        cron_svc.load_jobs()
        assert cron_svc._jobs["old-j1"].source == "user"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scheduling_tool.py::TestCronJobSource -v`
Expected: FAIL — `CronJob` has no `source` field

- [ ] **Step 3: Implement — add `source` field and update `load_jobs`**

In `picoclaw/scheduling/cron.py`, add to `CronJob` dataclass after line 32:
```python
source: str = "user"
```

In `load_jobs()`, update the `CronJob` construction (around line 90-100) to include:
```python
source=job_data.get("source", "user"),
```

Add it after the `payload=` line, before `consecutive_errors=`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scheduling_tool.py::TestCronJobSource -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Run existing cron tests to verify no regressions**

Run: `python -m pytest tests/test_cron.py -v`
Expected: All existing tests still pass

- [ ] **Step 6: Commit**

```bash
git add picoclaw/scheduling/cron.py tests/test_scheduling_tool.py
git commit -m "feat(cron): add source field to CronJob for agent-created job tracking"
```

---

### Task 2: Add CRUD methods to `CronService`

**Files:**
- Modify: `picoclaw/scheduling/cron.py:179-197` (after existing methods)
- Test: `tests/test_scheduling_tool.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/test_scheduling_tool.py`:

```python
class TestCronServiceCRUD:
    def test_add_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "New Job",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 300},
            "payload": {"message": "check deploy"},
            "source": "agent",
        })
        assert job.id.startswith("agent-")
        assert job.name == "New Job"
        assert job.source == "agent"
        assert job.enabled is True
        assert job.id in cron_svc._jobs

    def test_add_job_persists_to_yaml(self, cron_svc, tmp_path):
        cron_svc.add_job({
            "name": "Persist Job",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "hi"},
            "source": "agent",
        })
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert len(data["jobs"]) == 1
        assert data["jobs"][0]["source"] == "agent"

    def test_update_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "Update Me",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"},
            "source": "agent",
        })
        updated = cron_svc.update_job(job.id, payload={"message": "new"}, name="Updated")
        assert updated.name == "Updated"
        assert updated.payload["message"] == "new"

    def test_update_job_persists(self, cron_svc, tmp_path):
        job = cron_svc.add_job({
            "name": "Persist Update",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"},
            "source": "agent",
        })
        cron_svc.update_job(job.id, name="New Name")
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert data["jobs"][0]["name"] == "New Name"

    def test_update_job_not_found(self, cron_svc):
        with pytest.raises(KeyError):
            cron_svc.update_job("nonexistent", name="x")

    def test_remove_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "Remove Me",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "bye"},
            "source": "agent",
        })
        assert cron_svc.remove_job(job.id) is True
        assert job.id not in cron_svc._jobs

    def test_remove_job_not_found(self, cron_svc):
        assert cron_svc.remove_job("nonexistent") is False

    def test_remove_job_persists(self, cron_svc, tmp_path):
        job = cron_svc.add_job({
            "name": "Temp",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"},
            "source": "agent",
        })
        cron_svc.remove_job(job.id)
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert len(data["jobs"]) == 0

    def test_count_agent_jobs(self, cron_svc):
        cron_svc.add_job({
            "name": "Agent 1", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "a"}, "source": "agent",
        })
        cron_svc.add_job({
            "name": "Agent 2", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "b"}, "source": "agent",
        })
        # Manually add a user job
        cron_svc._jobs["user-j"] = CronJob(
            id="user-j", name="User", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "c"}, source="user",
        )
        assert cron_svc.count_agent_jobs() == 2

    def test_save_jobs_preserves_all_jobs(self, cron_svc, tmp_path):
        """Both user and agent jobs are written to YAML."""
        cron_svc._jobs["user-j"] = CronJob(
            id="user-j", name="User", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "c"}, source="user",
        )
        cron_svc.add_job({
            "name": "Agent", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "a"}, "source": "agent",
        })
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        # add_job calls _save_jobs which writes all jobs
        assert len(data["jobs"]) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scheduling_tool.py::TestCronServiceCRUD -v`
Expected: FAIL — `add_job`, `update_job`, `remove_job`, `count_agent_jobs` don't exist

- [ ] **Step 3: Implement CRUD methods**

Add the following methods to `CronService` in `picoclaw/scheduling/cron.py`, after `disable_job()` (after line 197):

```python
def add_job(self, job_dict: dict) -> CronJob:
    """Create a new cron job and persist to YAML."""
    import secrets
    name = job_dict["name"]
    slug = name.lower().replace(" ", "-")[:20]
    hash_suffix = secrets.token_hex(2)
    job_id = f"agent-{slug}-{hash_suffix}"

    job = CronJob(
        id=job_id,
        name=name,
        enabled=True,
        schedule_kind=job_dict["schedule_kind"],
        schedule_config=job_dict["schedule_config"],
        payload=job_dict.get("payload", {}),
        source=job_dict.get("source", "user"),
    )
    job.next_run = self._compute_next(job, time.time())

    with self._jobs_lock:
        self._jobs[job.id] = job
    self._save_jobs()
    return job

_MUTABLE_JOB_FIELDS = {"name", "schedule_kind", "schedule_config", "payload"}

def update_job(self, job_id: str, **fields) -> CronJob:
    """Update fields on an existing job and persist.

    Only fields in _MUTABLE_JOB_FIELDS can be updated.
    """
    with self._jobs_lock:
        if job_id not in self._jobs:
            raise KeyError(f"Job not found: {job_id}")
        job = self._jobs[job_id]
        for key, value in fields.items():
            if key in _MUTABLE_JOB_FIELDS:
                setattr(job, key, value)
        job.next_run = self._compute_next(job, time.time())
    self._save_jobs()
    return job

def remove_job(self, job_id: str) -> bool:
    """Remove a job and persist."""
    with self._jobs_lock:
        if job_id not in self._jobs:
            return False
        del self._jobs[job_id]
    self._save_jobs()
    return True

def count_agent_jobs(self) -> int:
    """Count jobs with source='agent'."""
    with self._jobs_lock:
        return sum(1 for j in self._jobs.values() if j.source == "agent")

def _save_jobs(self) -> None:
    """Serialize all jobs to cron.yaml."""
    with self._jobs_lock:
        jobs_list = []
        for job in self._jobs.values():
            entry = {
                "id": job.id,
                "name": job.name,
                "enabled": job.enabled,
                "source": job.source,
                "schedule": {"kind": job.schedule_kind, **job.schedule_config},
                "payload": job.payload,
            }
            jobs_list.append(entry)

    self.cron_path.parent.mkdir(parents=True, exist_ok=True)
    with open(self.cron_path, "w") as f:
        yaml.dump({"jobs": jobs_list}, f, default_flow_style=False)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scheduling_tool.py::TestCronServiceCRUD -v`
Expected: PASS (all tests)

- [ ] **Step 5: Run all cron tests for regressions**

Run: `python -m pytest tests/test_cron.py tests/test_cron_concurrency.py -v`
Expected: All pass

- [ ] **Step 6: Commit**

```bash
git add picoclaw/scheduling/cron.py tests/test_scheduling_tool.py
git commit -m "feat(cron): add CRUD methods for programmatic job management"
```

---

### Task 3: Add heartbeat control methods

**Files:**
- Modify: `picoclaw/scheduling/heartbeat.py:101-108` (after existing `status()`)
- Test: `tests/test_scheduling_tool.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/test_scheduling_tool.py`:

```python
from picoclaw.scheduling.heartbeat import HeartbeatService


@pytest.fixture
def hb_svc(tmp_path):
    svc = HeartbeatService(
        command_queue=CommandQueue(),
        gateway=MagicMock(),
        config=MagicMock(),
        bootstrap_loader=MagicMock(),
        memory_store=MagicMock(),
        base_dir=tmp_path,
        interval=60,
        active_hours=(8, 22),
    )
    return svc


class TestHeartbeatControl:
    def test_get_status(self, hb_svc, tmp_path):
        (tmp_path / "HEARTBEAT.md").write_text("Check the weather")
        status = hb_svc.get_status()
        assert status["interval"] == 60
        assert status["active_hours"] == (8, 22)
        assert status["running"] is False
        assert "Check the weather" in status["instruction"]

    def test_get_status_no_heartbeat_file(self, hb_svc):
        status = hb_svc.get_status()
        assert status["instruction"] == ""

    def test_set_interval(self, hb_svc):
        hb_svc.set_interval(120)
        assert hb_svc.interval == 120

    def test_set_interval_enforces_minimum(self, hb_svc):
        with pytest.raises(ValueError, match="minimum"):
            hb_svc.set_interval(5)

    def test_set_active_hours(self, hb_svc):
        hb_svc.set_active_hours("6-20")
        assert hb_svc.active_hours == (6, 20)

    def test_set_active_hours_invalid(self, hb_svc):
        with pytest.raises(ValueError):
            hb_svc.set_active_hours("abc")

    def test_set_active_hours_wraparound(self, hb_svc):
        hb_svc.set_active_hours("22-6")
        assert hb_svc.active_hours == (22, 6)

    def test_set_instruction(self, hb_svc, tmp_path):
        hb_svc.set_instruction("Monitor error rates every cycle")
        content = (tmp_path / "HEARTBEAT.md").read_text()
        assert content == "Monitor error rates every cycle"

    def test_set_instruction_creates_file(self, hb_svc, tmp_path):
        assert not (tmp_path / "HEARTBEAT.md").exists()
        hb_svc.set_instruction("New instruction")
        assert (tmp_path / "HEARTBEAT.md").exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scheduling_tool.py::TestHeartbeatControl -v`
Expected: FAIL — `get_status`, `set_interval`, `set_active_hours`, `set_instruction` don't exist

- [ ] **Step 3: Implement heartbeat control methods**

Add the following methods to `HeartbeatService` in `picoclaw/scheduling/heartbeat.py`, after the existing `status()` method (after line 108):

```python
def get_status(self) -> dict:
    """Return full status including instruction preview."""
    heartbeat_path = self.base_dir / "HEARTBEAT.md"
    instruction = ""
    if heartbeat_path.exists():
        instruction = heartbeat_path.read_text(encoding="utf-8").strip()

    with self._lock:
        return {
            "running": self._running,
            "last_run_at": self._last_run_at,
            "interval": self.interval,
            "active_hours": self.active_hours,
            "instruction": instruction,
        }

def set_interval(self, seconds: int) -> None:
    """Set heartbeat interval (session-only). Minimum 10 seconds."""
    if seconds < 10:
        raise ValueError(f"Interval minimum is 10 seconds, got {seconds}")
    self.interval = seconds

def set_active_hours(self, hours: str) -> None:
    """Parse 'H-H' string and set active hours (session-only)."""
    try:
        parts = hours.split("-")
        if len(parts) != 2:
            raise ValueError(f"Invalid format: {hours}")
        start, end = int(parts[0]), int(parts[1])
        if not (0 <= start <= 23 and 0 <= end <= 23):
            raise ValueError(f"Hours must be 0-23, got {start}-{end}")
    except (ValueError, IndexError) as e:
        raise ValueError(f"Invalid active hours format '{hours}': {e}")
    self.active_hours = (start, end)

def set_instruction(self, text: str) -> None:
    """Overwrite HEARTBEAT.md with new instruction (persisted)."""
    heartbeat_path = self.base_dir / "HEARTBEAT.md"
    heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
    heartbeat_path.write_text(text, encoding="utf-8")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scheduling_tool.py::TestHeartbeatControl -v`
Expected: PASS (all tests)

- [ ] **Step 5: Run existing heartbeat tests for regressions**

Run: `python -m pytest tests/test_heartbeat.py tests/test_heartbeat_concurrency.py -v`
Expected: All pass

- [ ] **Step 6: Commit**

```bash
git add picoclaw/scheduling/heartbeat.py tests/test_scheduling_tool.py
git commit -m "feat(heartbeat): add get_status, set_interval, set_active_hours, set_instruction methods"
```

---

### Task 4: Create the scheduling tool and controller

**Files:**
- Create: `picoclaw/tools/builtin/scheduling.py`
- Test: `tests/test_scheduling_tool.py`

- [ ] **Step 1: Write failing tests for the controller**

Append to `tests/test_scheduling_tool.py`:

```python
from picoclaw.tools.builtin.scheduling import (
    SchedulingController, init_scheduling, scheduling,
    parse_schedule,
)
from picoclaw.tools.base import FunctionTool, SafetyLevel


class TestParseSchedule:
    def test_every_seconds(self):
        kind, config = parse_schedule("every 30s")
        assert kind == "every"
        assert config == {"every_seconds": 30}

    def test_every_minutes(self):
        kind, config = parse_schedule("every 5m")
        assert kind == "every"
        assert config == {"every_seconds": 300}

    def test_every_hours(self):
        kind, config = parse_schedule("every 2h")
        assert kind == "every"
        assert config == {"every_seconds": 7200}

    def test_at_datetime(self):
        kind, config = parse_schedule("at 2026-03-25T14:00")
        assert kind == "at"
        assert config == {"at": "2026-03-25T14:00"}

    def test_cron_expression(self):
        kind, config = parse_schedule("0 */2 * * *")
        assert kind == "cron"
        assert config == {"expr": "0 */2 * * *"}

    def test_invalid_schedule(self):
        with pytest.raises(ValueError):
            parse_schedule("")


class TestSchedulingController:
    @pytest.fixture
    def controller(self, cron_svc, hb_svc):
        config = MagicMock()
        return SchedulingController(hb_svc, cron_svc, config)

    def test_heartbeat_status(self, controller, tmp_path):
        (tmp_path / "HEARTBEAT.md").write_text("Check things")
        result = controller.dispatch("heartbeat_status", {})
        assert "interval" in result
        assert "60" in result

    def test_set_heartbeat_interval(self, controller):
        result = controller.dispatch("set_heartbeat", {"interval": 120})
        assert "120" in result

    def test_set_heartbeat_interval_too_low(self, controller):
        result = controller.dispatch("set_heartbeat", {"interval": 5})
        assert result.startswith("Error:")

    def test_set_heartbeat_instruction(self, controller, tmp_path):
        result = controller.dispatch("set_heartbeat", {"instruction": "Monitor CPU"})
        assert "instruction" in result.lower()
        assert (tmp_path / "HEARTBEAT.md").read_text() == "Monitor CPU"

    def test_trigger_heartbeat(self, controller):
        result = controller.dispatch("trigger_heartbeat", {})
        assert "triggered" in result.lower() or "enqueued" in result.lower()

    def test_list_jobs_empty(self, controller):
        result = controller.dispatch("list_jobs", {})
        assert "no" in result.lower() or "0" in result

    def test_create_job(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Deploy Check",
            "schedule": "every 5m",
            "message": "check deploy status",
        })
        assert "agent-" in result
        assert "Deploy Check" in result or "deploy-check" in result

    def test_create_job_missing_name(self, controller):
        result = controller.dispatch("create_job", {
            "schedule": "every 5m",
            "message": "check",
        })
        assert result.startswith("Error:")

    def test_create_job_enforces_min_interval(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Too Fast",
            "schedule": "every 5s",
            "message": "spam",
        })
        assert result.startswith("Error:")

    def test_create_job_enforces_max_count(self, controller, cron_svc):
        # Fill up to 20 agent jobs
        for i in range(20):
            cron_svc.add_job({
                "name": f"Job {i}", "schedule_kind": "every",
                "schedule_config": {"every_seconds": 60},
                "payload": {"message": "x"}, "source": "agent",
            })
        result = controller.dispatch("create_job", {
            "name": "One Too Many",
            "schedule": "every 1m",
            "message": "overflow",
        })
        assert result.startswith("Error:")

    def test_enable_disable_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Toggle", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("disable_job", {"job_id": job.id})
        assert "disabled" in result.lower()
        assert cron_svc._jobs[job.id].enabled is False

        result = controller.dispatch("enable_job", {"job_id": job.id})
        assert "enabled" in result.lower()
        assert cron_svc._jobs[job.id].enabled is True

    def test_delete_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Delete Me", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("delete_job", {"job_id": job.id})
        assert "deleted" in result.lower() or "removed" in result.lower()
        assert job.id not in cron_svc._jobs

    def test_create_job_missing_schedule(self, controller):
        result = controller.dispatch("create_job", {
            "name": "No Schedule",
            "message": "check",
        })
        assert result.startswith("Error:")

    def test_create_job_missing_message(self, controller):
        result = controller.dispatch("create_job", {
            "name": "No Message",
            "schedule": "every 5m",
        })
        assert result.startswith("Error:")

    def test_create_job_cron_too_frequent(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Too Frequent Cron",
            "schedule": "* * * * *",  # every minute is fine (60s > 10s)
            "message": "ok",
        })
        # every-minute cron should succeed (60s >= 10s)
        assert not result.startswith("Error:")

    def test_update_job_min_interval(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Update Interval", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("update_job", {
            "job_id": job.id,
            "schedule": "every 5s",
        })
        assert result.startswith("Error:")

    def test_unknown_action(self, controller):
        result = controller.dispatch("nonexistent", {})
        assert result.startswith("Error:")

    def test_update_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Update", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"}, "source": "agent",
        })
        result = controller.dispatch("update_job", {
            "job_id": job.id,
            "message": "new msg",
            "schedule": "every 10m",
        })
        assert "updated" in result.lower()
        assert cron_svc._jobs[job.id].payload["message"] == "new msg"
        assert cron_svc._jobs[job.id].schedule_config["every_seconds"] == 600


class TestSchedulingToolRegistration:
    def test_scheduling_is_function_tool(self):
        assert isinstance(scheduling, FunctionTool)
        assert scheduling.name == "scheduling"
        assert scheduling.safety_level == SafetyLevel.MODERATE

    def test_scheduling_has_action_param(self):
        params = scheduling.parameters
        assert "action" in params["properties"]
        assert "action" in params["required"]

    def test_scheduling_has_full_description(self):
        """The description override includes the full action list for the LLM."""
        assert "heartbeat_status" in scheduling.description
        assert "create_job" in scheduling.description
        assert "Schedule formats" in scheduling.description
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scheduling_tool.py::TestParseSchedule tests/test_scheduling_tool.py::TestSchedulingController tests/test_scheduling_tool.py::TestSchedulingToolRegistration -v`
Expected: FAIL — module doesn't exist

- [ ] **Step 3: Implement the scheduling tool module**

Create `picoclaw/tools/builtin/scheduling.py`:

```python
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
            return f"Error: Unknown action '{action}'. Valid actions: {', '.join(['heartbeat_status', 'set_heartbeat', 'trigger_heartbeat', 'list_jobs', 'create_job', 'update_job', 'enable_job', 'disable_job', 'delete_job'])}"

        try:
            return handler(params)
        except Exception as e:
            return f"Error: {e}"

    def _heartbeat_status(self, params: dict) -> str:
        status = self._hb.get_status()
        instruction = status["instruction"]
        preview = (instruction[:100] + "...") if len(instruction) > 100 else instruction
        last_run = status["last_run_at"]
        last_str = "never" if last_run == 0 else f"{last_run:.0f}"
        s, e = status["active_hours"]
        return (
            f"Running: {status['running']}\n"
            f"Last run: {last_str}\n"
            f"Interval: {status['interval']}s\n"
            f"Active hours: {s}:00-{e}:00\n"
            f"Instruction: {preview or '(empty)'}"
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
        result = self._hb.trigger()
        return result

    def _list_jobs(self, params: dict) -> str:
        jobs = self._cron.get_jobs()
        if not jobs:
            return "No cron jobs configured."
        lines = []
        for j in jobs:
            status = "enabled" if j.enabled else "disabled"
            lines.append(
                f"- {j.id} ({j.name}) [{status}] "
                f"schedule={j.schedule_kind} source={j.source} "
                f"errors={j.consecutive_errors}"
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

        # Enforce max agent jobs
        if self._cron.count_agent_jobs() >= MAX_AGENT_JOBS:
            return f"Error: Maximum of {MAX_AGENT_JOBS} agent-created jobs reached."

        # Parse and validate schedule
        kind, config = parse_schedule(schedule_str)

        # Enforce min interval for "every" schedules
        if kind == "every" and config.get("every_seconds", 0) < MIN_INTERVAL_SECONDS:
            return f"Error: Minimum interval is {MIN_INTERVAL_SECONDS} seconds."

        # Enforce min interval for cron expressions
        if kind == "cron":
            from croniter import croniter
            from datetime import datetime
            now = datetime.now()
            cron = croniter(config["expr"], now)
            next1 = cron.get_next(datetime)
            next2 = cron.get_next(datetime)
            gap = (next2 - next1).total_seconds()
            if gap < MIN_INTERVAL_SECONDS:
                return f"Error: Cron expression fires every {gap:.0f}s, minimum is {MIN_INTERVAL_SECONDS}s."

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

        updates = {}
        if "name" in params:
            updates["name"] = params["name"]
        if "message" in params:
            updates["payload"] = {"message": params["message"]}
        if "schedule" in params:
            kind, config = parse_schedule(params["schedule"])
            if kind == "every" and config.get("every_seconds", 0) < MIN_INTERVAL_SECONDS:
                return f"Error: Minimum interval is {MIN_INTERVAL_SECONDS} seconds."
            if kind == "cron":
                from croniter import croniter
                from datetime import datetime
                now = datetime.now()
                cron = croniter(config["expr"], now)
                next1 = cron.get_next(datetime)
                next2 = cron.get_next(datetime)
                gap = (next2 - next1).total_seconds()
                if gap < MIN_INTERVAL_SECONDS:
                    return f"Error: Cron expression fires every {gap:.0f}s, minimum is {MIN_INTERVAL_SECONDS}s."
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scheduling_tool.py::TestParseSchedule tests/test_scheduling_tool.py::TestSchedulingController tests/test_scheduling_tool.py::TestSchedulingToolRegistration -v`
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/scheduling.py tests/test_scheduling_tool.py
git commit -m "feat: add scheduling tool with controller for agent heartbeat/cron control"
```

---

### Task 5: Register the tool and wire startup

**Files:**
- Modify: `picoclaw/tools/builtin/__init__.py`
- Modify: `picoclaw/tools/registry.py:33-46`
- Modify: `picoclaw/cli/main.py:113-114`
- Test: `tests/test_scheduling_tool.py`

- [ ] **Step 1: Write failing test**

Append to `tests/test_scheduling_tool.py`:

```python
class TestToolDiscovery:
    def test_scheduling_tool_discovered(self):
        from picoclaw.tools.registry import discover_tools, get_tool
        discover_tools(force=True)
        tool = get_tool("scheduling")
        assert tool is not None
        assert tool.name == "scheduling"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_scheduling_tool.py::TestToolDiscovery -v`
Expected: FAIL — scheduling tool not in registry (not imported by `_collect_builtin_tools`)

- [ ] **Step 3: Update `__init__.py`**

In `picoclaw/tools/builtin/__init__.py`, add the import:

```python
from . import files
from . import shell
from . import web
from . import scheduling

__all__ = ["shell", "files", "web", "scheduling"]
```

- [ ] **Step 4: Update `_collect_builtin_tools` in registry**

In `picoclaw/tools/registry.py`, update `_collect_builtin_tools()`:

```python
def _collect_builtin_tools() -> list["Tool"]:
    """Collect all builtin tools from the builtin modules."""
    from picoclaw.tools.builtin import shell as shell_mod
    from picoclaw.tools.builtin import files as files_mod
    from picoclaw.tools.builtin import web as web_mod
    from picoclaw.tools.builtin import scheduling as scheduling_mod
    from .base import FunctionTool

    tools = []
    for mod in [shell_mod, files_mod, web_mod, scheduling_mod]:
        for name in dir(mod):
            obj = getattr(mod, name)
            if isinstance(obj, FunctionTool):
                tools.append(obj)
    return tools
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m pytest tests/test_scheduling_tool.py::TestToolDiscovery -v`
Expected: PASS

- [ ] **Step 6: Wire `init_scheduling()` in `cli/main.py`**

**Important:** The current `main()` calls `discover_tools()` at line 114 and uses the `tools` variable at line 157 when constructing the `Router`. We need to move both the tool discovery AND the Router construction to after the scheduling services are created. Here's the exact change:

1. **Remove** lines 113-115 (`# Register tools` / `discover_tools` / `tools = get_all_tools()`).

2. **After** `cron_service` creation (after line 189), **before** the command handler factory, add:

```python
# Wire scheduling tool with live services, then discover all tools
from picoclaw.tools.builtin.scheduling import init_scheduling
init_scheduling(heartbeat_service, cron_service, config)
discover_tools(plugins_dir=config.plugins_dir)
tools = get_all_tools()
```

3. The `Router(...)` construction at lines 153-159 already references `tools`, so it must stay after this block. Since Router is currently at line 153 (before services), **move the Router construction** to after the `tools = get_all_tools()` line. The `agent_manager` and other Router dependencies are ready by line 146, so the only blocker was `tools`.

The resulting order in `main()` after these changes:
```
... (sessions, bindings, bootstrap, prompt_builder, agent_manager, resilience) ...
... (command_queue, gateway, delivery) ...
... (heartbeat_service, cron_service) ...
init_scheduling(heartbeat_service, cron_service, config)
discover_tools(plugins_dir=config.plugins_dir)
tools = get_all_tools()
router = Router(binding_table=..., agent_manager=..., store=store, tools=tools, ...)
gateway._router = router  # (or however router is wired to gateway)
```

**Note:** Currently `Router` is passed to `Gateway` at construction (line 163). Since we're moving `Router` after `Gateway`, change the Gateway construction to pass `router=None` initially, then set `gateway._router = router` after Router is created. Alternatively, since `Gateway.__init__` stores `self._router = router`, we can simply assign it after:
```python
gateway = Gateway(router=None, command_queue=command_queue)
# ... (delivery, heartbeat, cron, tool discovery) ...
router = Router(...)
gateway._router = router
```

- [ ] **Step 7: Run all tests**

Run: `python -m pytest tests/test_scheduling_tool.py -v`
Expected: All pass

- [ ] **Step 8: Run the full test suite for regressions**

Run: `python -m pytest tests/ -v --timeout=30`
Expected: All pass (existing tests unaffected)

- [ ] **Step 9: Commit**

```bash
git add picoclaw/tools/builtin/__init__.py picoclaw/tools/registry.py picoclaw/cli/main.py tests/test_scheduling_tool.py
git commit -m "feat: register scheduling tool and wire init at startup"
```

---

### Task 6: Smoke test — manual verification

**Files:** None (manual test only)

- [ ] **Step 1: Start PicoClaw and verify tool is registered**

Run: `python picoclaw`

Verify the agent starts without errors. Type `/help` to confirm the system works.

- [ ] **Step 2: Test via conversation**

In the CLI, ask the agent: "What cron jobs do I have?" — the agent should call the `scheduling` tool with `action: "list_jobs"`.

Ask: "What's my heartbeat status?" — should call `action: "heartbeat_status"`.

- [ ] **Step 3: Commit final state if any tweaks were needed**

```bash
git add -A && git commit -m "chore: final adjustments from smoke test"
```

Only commit if changes were made during smoke testing.
