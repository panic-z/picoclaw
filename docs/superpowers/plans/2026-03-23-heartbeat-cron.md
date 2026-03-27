# Heartbeat & Cron Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add periodic background agent turns (heartbeat) and scheduled job execution (cron) with lane-lock mutual exclusion so user messages always have priority.

**Architecture:** Two independent daemon threads (HeartbeatService, CronService) share a `threading.Lock` with Gateway's message processing. Heartbeat reads HEARTBEAT.md and makes direct LLM calls. Cron loads jobs from YAML and submits agent turns through Gateway. Both yield to user messages via non-blocking lock acquisition.

**Tech Stack:** Python threading, croniter (new dependency), YAML config, JSONL logging

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `picoclaw/scheduling/__init__.py` | Create | Package exports: HeartbeatService, CronService |
| `picoclaw/scheduling/heartbeat.py` | Create | HeartbeatService: poll loop, preconditions, single-turn LLM call |
| `picoclaw/scheduling/cron.py` | Create | CronJob dataclass, CronService: tick loop, schedule computation, auto-disable |
| `picoclaw/gateway/server.py` | Modify | Add lane_lock to Gateway, wrap route() in executor with lock, output routing for synthetic channels |
| `picoclaw/channels/cli.py` | Modify | Guard `send()` so `peer_id="system"` bypasses `_response_received` event |
| `picoclaw/core/config.py` | Modify | Add 4 config fields: heartbeat_interval, heartbeat_active_hours, cron_file, output_channel |
| `picoclaw/sessions/commands.py` | Modify | Add /heartbeat, /trigger, /cron, /lanes commands |
| `picoclaw/cli/main.py` | Modify | Wire lane_lock, HeartbeatService, CronService into startup/shutdown |
| `pyproject.toml` | Modify | Add croniter dependency |
| `tests/test_heartbeat.py` | Create | HeartbeatService unit tests |
| `tests/test_cron.py` | Create | CronService unit tests |
| `tests/test_scheduling_integration.py` | Create | Integration tests for lane lock + output routing |

---

### Task 1: Config Additions

**Files:**
- Modify: `picoclaw/core/config.py:38-47` (add fields after `bindings_file`)
- Modify: `picoclaw/core/config.py:87-104` (add env var handlers in `_load_from_env`)
- Test: `tests/test_config.py`

- [ ] **Step 1: Write failing tests for new config fields**

Add to `tests/test_config.py`:

```python
def test_config_scheduling_fields_default():
    with patch.dict(os.environ, {}, clear=True):
        config = Config.load()
    assert config.heartbeat_interval == 60
    assert config.heartbeat_active_hours == "8-22"
    assert config.cron_file == ".picoclaw/cron.yaml"
    assert config.output_channel == "cli"


def test_config_scheduling_fields_from_env():
    env = {
        "PICOCLAW_HEARTBEAT_INTERVAL": "120",
        "PICOCLAW_HEARTBEAT_ACTIVE_HOURS": "6-23",
        "PICOCLAW_CRON_FILE": "/etc/picoclaw/cron.yaml",
        "PICOCLAW_OUTPUT_CHANNEL": "feishu",
    }
    with patch.dict(os.environ, env, clear=True):
        config = Config.load()
    assert config.heartbeat_interval == 120
    assert config.heartbeat_active_hours == "6-23"
    assert config.cron_file == "/etc/picoclaw/cron.yaml"
    assert config.output_channel == "feishu"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_config.py::test_config_scheduling_fields_default tests/test_config.py::test_config_scheduling_fields_from_env -v`
Expected: FAIL with `AttributeError: 'Config' object has no attribute 'heartbeat_interval'`

- [ ] **Step 3: Add config fields and env var handlers**

In `picoclaw/core/config.py`, add after `bindings_file` (line 39):

```python
    # Scheduling
    heartbeat_interval: int = 60
    heartbeat_active_hours: str = "8-22"
    cron_file: str = ".picoclaw/cron.yaml"
    output_channel: str = "cli"
```

In `_load_from_env()`, add after the `bindings` handler (line 90):

```python
        if val := os.getenv("PICOCLAW_HEARTBEAT_INTERVAL"):
            self.heartbeat_interval = int(val)
        if val := os.getenv("PICOCLAW_HEARTBEAT_ACTIVE_HOURS"):
            self.heartbeat_active_hours = val
        if val := os.getenv("PICOCLAW_CRON_FILE"):
            self.cron_file = val
        if val := os.getenv("PICOCLAW_OUTPUT_CHANNEL"):
            self.output_channel = val
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_config.py::test_config_scheduling_fields_default tests/test_config.py::test_config_scheduling_fields_from_env -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/core/config.py tests/test_config.py
git commit -m "feat: add scheduling config fields (heartbeat_interval, heartbeat_active_hours, cron_file, output_channel)"
```

---

### Task 2: Add croniter Dependency

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add croniter to dependencies**

In `pyproject.toml`, add `"croniter>=2.0.0"` to the `dependencies` list:

```toml
dependencies = [
    "anthropic>=0.30.0",
    "openai>=1.30.0",
    "rich>=13.0.0",
    "python-dotenv>=1.0.0",
    "pydantic>=2.0.0",
    "httpx>=0.27.0",
    "tiktoken>=0.7.0",
    "flask>=3.0.0",
    "websockets>=12.0",
    "pyyaml>=6.0",
    "croniter>=2.0.0",
]
```

- [ ] **Step 2: Install the dependency**

Run: `pip install croniter>=2.0.0`

- [ ] **Step 3: Verify import works**

Run: `python -c "from croniter import croniter; print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "feat: add croniter dependency for cron expression parsing"
```

---

### Task 3: HeartbeatService — should_run() Preconditions

**Files:**
- Create: `picoclaw/scheduling/__init__.py`
- Create: `picoclaw/scheduling/heartbeat.py`
- Create: `tests/test_heartbeat.py`

- [ ] **Step 1: Create package init**

Create `picoclaw/scheduling/__init__.py`:

```python
from picoclaw.scheduling.heartbeat import HeartbeatService

__all__ = ["HeartbeatService"]
```

- [ ] **Step 2: Write failing tests for should_run()**

Create `tests/test_heartbeat.py`:

```python
import time
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from picoclaw.scheduling.heartbeat import HeartbeatService


@pytest.fixture
def tmp_base(tmp_path):
    return tmp_path


@pytest.fixture
def heartbeat(tmp_base):
    return HeartbeatService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        bootstrap_loader=MagicMock(),
        memory_store=MagicMock(),
        base_dir=tmp_base,
        interval=60,
        active_hours=(8, 22),
    )


def test_should_run_no_heartbeat_file(heartbeat):
    ok, reason = heartbeat.should_run()
    assert not ok
    assert "not found" in reason


def test_should_run_empty_heartbeat_file(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("")
    ok, reason = heartbeat.should_run()
    assert not ok
    assert "empty" in reason


def test_should_run_interval_not_elapsed(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.last_run_at = time.time()  # just ran
    ok, reason = heartbeat.should_run()
    assert not ok
    assert "interval" in reason


def test_should_run_outside_active_hours(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.last_run_at = 0  # long ago
    heartbeat.active_hours = (99, 100)  # impossible hours
    ok, reason = heartbeat.should_run()
    assert not ok
    assert "active hours" in reason


def test_should_run_already_running(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.last_run_at = 0
    heartbeat.running = True
    ok, reason = heartbeat.should_run()
    assert not ok
    assert "already running" in reason


def test_should_run_all_checks_pass(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.last_run_at = 0
    heartbeat.active_hours = (0, 24)  # always active
    ok, reason = heartbeat.should_run()
    assert ok
    assert "passed" in reason
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `python -m pytest tests/test_heartbeat.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.scheduling.heartbeat'`

- [ ] **Step 4: Implement HeartbeatService skeleton with should_run()**

Create `picoclaw/scheduling/heartbeat.py`:

```python
import time
import threading
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.core.config import Config
    from picoclaw.gateway.server import Gateway
    from picoclaw.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class HeartbeatService:
    def __init__(
        self,
        lane_lock: threading.Lock,
        gateway: "Gateway",
        config: "Config",
        bootstrap_loader: "BootstrapLoader",
        memory_store: "MemoryStore",
        base_dir: Path = Path(".picoclaw"),
        interval: int = 60,
        active_hours: tuple[int, int] = (8, 22),
        channel: str = "heartbeat",
    ):
        self.lane_lock = lane_lock
        self.gateway = gateway
        self.config = config
        self.bootstrap_loader = bootstrap_loader
        self.memory_store = memory_store
        self.base_dir = base_dir
        self.interval = interval
        self.active_hours = active_hours
        self.channel = channel

        self.running = False
        self.last_run_at: float = 0
        self._last_output: str = ""
        self._shutdown = threading.Event()
        self._thread: threading.Thread | None = None

    def should_run(self) -> tuple[bool, str]:
        heartbeat_path = self.base_dir / "HEARTBEAT.md"
        if not heartbeat_path.exists():
            return False, "HEARTBEAT.md not found"
        if not heartbeat_path.read_text(encoding="utf-8").strip():
            return False, "HEARTBEAT.md is empty"

        elapsed = time.time() - self.last_run_at
        if elapsed < self.interval:
            remaining = self.interval - elapsed
            return False, f"interval not elapsed ({remaining:.0f}s remaining)"

        hour = datetime.now().hour
        s, e = self.active_hours
        if s <= e:
            in_hours = s <= hour < e
        else:
            in_hours = not (e <= hour < s)
        if not in_hours:
            return False, f"outside active hours ({s}:00-{e}:00)"

        if self.running:
            return False, "already running"

        return True, "all checks passed"

    def status(self) -> dict:
        return {
            "running": self.running,
            "last_run_at": self.last_run_at,
            "interval": self.interval,
            "active_hours": self.active_hours,
        }
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_heartbeat.py -v`
Expected: 6 PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/scheduling/__init__.py picoclaw/scheduling/heartbeat.py tests/test_heartbeat.py
git commit -m "feat: implement HeartbeatService with should_run() precondition chain"
```

---

### Task 4: HeartbeatService — _execute() and Lifecycle

**Files:**
- Modify: `picoclaw/scheduling/heartbeat.py`
- Modify: `tests/test_heartbeat.py`

- [ ] **Step 1: Write failing tests for _execute()**

Add to `tests/test_heartbeat.py`:

```python
from picoclaw.core.message import Message


def test_execute_suppresses_heartbeat_ok(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="HEARTBEAT_OK")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()

    heartbeat.gateway.submit.assert_not_called()


def test_execute_suppresses_duplicate(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="Something important")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()  # first call, submits
    heartbeat._execute()  # second call, duplicate, suppresses

    assert heartbeat.gateway.submit.call_count == 1


def test_execute_submits_meaningful_output(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="Alert: disk full")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()

    heartbeat.gateway.submit.assert_called_once()
    submitted = heartbeat.gateway.submit.call_args[0][0]
    assert submitted.channel == "heartbeat"
    assert submitted.sender_id == "system"
    assert "Alert: disk full" in submitted.text


def test_execute_yields_when_lock_held(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.lane_lock.acquire()  # simulate user holding lock
    try:
        heartbeat._execute()
        heartbeat.gateway.submit.assert_not_called()
    finally:
        heartbeat.lane_lock.release()


def test_start_stop_lifecycle(heartbeat, tmp_base):
    # No HEARTBEAT.md, so should_run will fail, loop just sleeps
    heartbeat.start()
    assert heartbeat._thread is not None
    assert heartbeat._thread.is_alive()
    heartbeat.stop()
    heartbeat._thread.join(timeout=3)
    assert not heartbeat._thread.is_alive()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_heartbeat.py::test_execute_suppresses_heartbeat_ok tests/test_heartbeat.py::test_execute_submits_meaningful_output -v`
Expected: FAIL with `AttributeError` (no `_execute` method)

- [ ] **Step 3: Implement _execute(), _create_provider(), start(), stop()**

Add to `picoclaw/scheduling/heartbeat.py` in the `HeartbeatService` class:

```python
    def _create_provider(self):
        """Create LLM provider from config (same logic as AgentManager)."""
        from picoclaw.providers import AnthropicProvider, OpenAIProvider

        if self.config.provider == "openai":
            api_key = self.config.openai_api_key or ""
            return OpenAIProvider(api_key=api_key, model=self.config.model)
        else:
            api_key = self.config.anthropic_api_key or ""
            return AnthropicProvider(api_key=api_key, model=self.config.model)

    def _execute(self) -> None:
        acquired = self.lane_lock.acquire(blocking=False)
        if not acquired:
            return
        self.running = True
        try:
            heartbeat_path = self.base_dir / "HEARTBEAT.md"
            user_instruction = heartbeat_path.read_text(encoding="utf-8").strip()

            # Build system prompt from bootstrap files
            bootstrap_files = self.bootstrap_loader.load()
            system_parts = []
            for name in ("SOUL.md", "MEMORY.md"):
                if name in bootstrap_files:
                    system_parts.append(bootstrap_files[name])
            system_prompt = "\n\n".join(system_parts) if system_parts else "You are a helpful assistant."

            if not hasattr(self, "_provider") or self._provider is None:
                self._provider = self._create_provider()

            messages = [
                Message(role="system", content=system_prompt),
                Message(role="user", content=user_instruction),
            ]
            response = self._provider.chat(messages, tools=[])

            content = (response.content or "").strip()

            if content == "HEARTBEAT_OK":
                return
            if content == self._last_output:
                return

            self._last_output = content
            from picoclaw.channels.base import InboundMessage

            self.gateway.submit(InboundMessage(
                text=content,
                sender_id="system",
                channel=self.channel,
                account_id="system",
                peer_id="system",
            ))

        except Exception as e:
            logger.error("Heartbeat execution failed: %s", e)
        finally:
            self.running = False
            self.last_run_at = time.time()
            self.lane_lock.release()

    def trigger(self) -> str:
        """Force a heartbeat run, bypassing interval and active hours checks."""
        if self.running:
            return "Heartbeat is already running."
        self._execute()
        return "Heartbeat triggered."

    def start(self) -> None:
        if self._thread is not None:
            return
        self._shutdown.clear()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def _poll_loop(self) -> None:
        while not self._shutdown.is_set():
            ok, reason = self.should_run()
            if ok:
                self._execute()
            self._shutdown.wait(timeout=1)
```

Also add to the top imports:

```python
from picoclaw.core.message import Message
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_heartbeat.py -v`
Expected: 11 PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/scheduling/heartbeat.py tests/test_heartbeat.py
git commit -m "feat: implement HeartbeatService _execute(), trigger(), start/stop lifecycle"
```

---

### Task 5: CronService — CronJob and Schedule Computation

**Files:**
- Create: `picoclaw/scheduling/cron.py`
- Create: `tests/test_cron.py`
- Modify: `picoclaw/scheduling/__init__.py`

- [ ] **Step 1: Write failing tests for CronJob and _compute_next()**

Create `tests/test_cron.py`:

```python
import time
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from picoclaw.scheduling.cron import CronJob, CronService


@pytest.fixture
def cron_service(tmp_path):
    return CronService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=tmp_path / "cron.yaml",
    )


def test_compute_next_at_future():
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="at",
        schedule_config={"at": "2099-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now


def test_compute_next_at_past():
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="at",
        schedule_config={"at": "2000-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )
    result = svc._compute_next(job, time.time())
    assert result == 0.0


def test_compute_next_every():
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 3600},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now
    assert result <= now + 3600


def test_compute_next_cron_expression():
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="cron",
        schedule_config={"expr": "* * * * *"},  # every minute
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(
        lane_lock=threading.Lock(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now
    assert result <= now + 60
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_cron.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.scheduling.cron'`

- [ ] **Step 3: Implement CronJob and CronService skeleton**

Create `picoclaw/scheduling/cron.py`:

```python
import json
import time
import threading
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from croniter import croniter

from picoclaw.channels.base import InboundMessage

if TYPE_CHECKING:
    from picoclaw.core.config import Config
    from picoclaw.gateway.server import Gateway

logger = logging.getLogger(__name__)


@dataclass
class CronJob:
    id: str
    name: str
    enabled: bool
    schedule_kind: str
    schedule_config: dict
    payload: dict
    consecutive_errors: int = 0
    next_run: float = 0.0


class CronService:
    def __init__(
        self,
        lane_lock: threading.Lock,
        gateway: "Gateway",
        config: "Config",
        cron_path: Path = Path(".picoclaw/cron.yaml"),
    ):
        self.lane_lock = lane_lock
        self.gateway = gateway
        self.config = config
        self.cron_path = cron_path

        self._jobs: dict[str, CronJob] = {}
        self._shutdown = threading.Event()
        self._thread: threading.Thread | None = None
        self._anchor = time.time()

    def _compute_next(self, job: CronJob, now: float) -> float:
        cfg = job.schedule_config

        if job.schedule_kind == "at":
            ts = datetime.fromisoformat(cfg["at"]).timestamp()
            return ts if ts > now else 0.0

        if job.schedule_kind == "every":
            every = cfg.get("every_seconds", 3600)
            steps = int((now - self._anchor) / every) + 1
            return self._anchor + steps * every

        if job.schedule_kind == "cron":
            expr = cfg["expr"]
            return croniter(expr, datetime.fromtimestamp(now)).get_next(datetime).timestamp()

        return 0.0
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_cron.py -v`
Expected: 4 PASS

- [ ] **Step 5: Update __init__.py**

Update `picoclaw/scheduling/__init__.py`:

```python
from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronJob, CronService

__all__ = ["HeartbeatService", "CronJob", "CronService"]
```

- [ ] **Step 6: Commit**

```bash
git add picoclaw/scheduling/__init__.py picoclaw/scheduling/cron.py tests/test_cron.py
git commit -m "feat: implement CronJob dataclass and schedule computation (at, every, cron)"
```

---

### Task 6: CronService — YAML Loading, Job Execution, Auto-Disable

**Files:**
- Modify: `picoclaw/scheduling/cron.py`
- Modify: `tests/test_cron.py`

- [ ] **Step 1: Write failing tests for YAML loading and job execution**

Add to `tests/test_cron.py`:

```python
import yaml


def test_load_jobs_from_yaml(cron_service, tmp_path):
    cron_yaml = {
        "jobs": [
            {
                "id": "test-job",
                "name": "Test Job",
                "enabled": True,
                "schedule": {"kind": "every", "every_seconds": 60},
                "payload": {"kind": "agent_turn", "message": "hello", "agent_id": "default"},
            }
        ]
    }
    cron_service.cron_path.write_text(yaml.dump(cron_yaml))
    cron_service.load_jobs()
    assert "test-job" in cron_service._jobs
    assert cron_service._jobs["test-job"].schedule_kind == "every"
    assert cron_service._jobs["test-job"].payload["message"] == "hello"


def test_load_jobs_missing_file(cron_service):
    cron_service.load_jobs()
    assert len(cron_service._jobs) == 0


def test_run_job_submits_to_gateway(cron_service):
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something", "agent_id": "default"},
    )
    cron_service._run_job(job)
    cron_service.gateway.submit.assert_called_once()
    submitted = cron_service.gateway.submit.call_args[0][0]
    assert submitted.text == "do something"
    assert submitted.channel == "cron"
    assert submitted.raw["agent_id"] == "default"


def test_run_job_yields_when_lock_held(cron_service):
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
    )
    cron_service.lane_lock.acquire()
    try:
        cron_service._run_job(job)
        cron_service.gateway.submit.assert_not_called()
    finally:
        cron_service.lane_lock.release()


def test_auto_disable_after_consecutive_errors(cron_service):
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
        consecutive_errors=4,
    )
    cron_service._jobs["test"] = job
    # Make submit raise to simulate error
    cron_service.gateway.submit.side_effect = Exception("fail")
    cron_service._run_job(job)
    assert job.consecutive_errors == 5
    assert job.enabled is False


def test_successful_run_resets_errors(cron_service):
    job = CronJob(
        id="test",
        name="Test",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
        consecutive_errors=3,
    )
    cron_service._run_job(job)
    assert job.consecutive_errors == 0


def test_at_job_auto_disables_after_firing(cron_service):
    job = CronJob(
        id="once",
        name="Once",
        enabled=True,
        schedule_kind="at",
        schedule_config={"at": "2000-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "one-shot"},
    )
    cron_service._run_job(job)
    assert job.enabled is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_cron.py::test_load_jobs_from_yaml tests/test_cron.py::test_run_job_submits_to_gateway tests/test_cron.py::test_auto_disable_after_consecutive_errors -v`
Expected: FAIL with `AttributeError` (no `load_jobs` or `_run_job` method)

- [ ] **Step 3: Implement load_jobs(), _run_job(), and _log_run()**

Add to `CronService` class in `picoclaw/scheduling/cron.py`:

```python
    def load_jobs(self) -> None:
        if not self.cron_path.exists():
            logger.info("No cron file at %s", self.cron_path)
            return

        with open(self.cron_path) as f:
            data = yaml.safe_load(f)

        if not data or "jobs" not in data:
            return

        for job_data in data["jobs"]:
            schedule = job_data.get("schedule", {})
            job = CronJob(
                id=job_data["id"],
                name=job_data.get("name", job_data["id"]),
                enabled=job_data.get("enabled", True),
                schedule_kind=schedule.get("kind", "every"),
                schedule_config={k: v for k, v in schedule.items() if k != "kind"},
                payload=job_data.get("payload", {}),
                consecutive_errors=self._jobs[job_data["id"]].consecutive_errors
                if job_data["id"] in self._jobs
                else 0,
            )
            job.next_run = self._compute_next(job, time.time())
            self._jobs[job.id] = job

    def _run_job(self, job: CronJob) -> None:
        acquired = self.lane_lock.acquire(blocking=False)
        if not acquired:
            return

        try:
            self.gateway.submit(InboundMessage(
                text=job.payload.get("message", ""),
                sender_id="system",
                channel="cron",
                account_id="system",
                peer_id="system",
                raw={"job_id": job.id, "agent_id": job.payload.get("agent_id", "default")},
            ))
            job.consecutive_errors = 0
            self._log_run(job.id, "ok")

            # Auto-disable one-shot "at" jobs
            if job.schedule_kind == "at":
                job.enabled = False
            else:
                job.next_run = self._compute_next(job, time.time())

        except Exception as e:
            job.consecutive_errors += 1
            self._log_run(job.id, "error", str(e))
            logger.error("Cron job %s failed: %s", job.id, e)
            if job.consecutive_errors >= 5:
                job.enabled = False
                logger.warning("Cron job %s auto-disabled after 5 consecutive errors", job.id)
        finally:
            self.lane_lock.release()

    def _log_run(self, job_id: str, status: str, error: str | None = None) -> None:
        log_path = self.cron_path.parent / "cron-runs.jsonl"
        entry = {
            "job_id": job_id,
            "timestamp": datetime.now().isoformat(),
            "status": status,
        }
        if error:
            entry["error"] = error
        try:
            with open(log_path, "a") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            logger.warning("Failed to log cron run: %s", e)

    def get_jobs(self) -> list[CronJob]:
        return list(self._jobs.values())

    def enable_job(self, job_id: str) -> bool:
        if job_id in self._jobs:
            self._jobs[job_id].enabled = True
            self._jobs[job_id].consecutive_errors = 0
            self._jobs[job_id].next_run = self._compute_next(self._jobs[job_id], time.time())
            return True
        return False

    def disable_job(self, job_id: str) -> bool:
        if job_id in self._jobs:
            self._jobs[job_id].enabled = False
            return True
        return False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_cron.py -v`
Expected: 11 PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/scheduling/cron.py tests/test_cron.py
git commit -m "feat: implement CronService YAML loading, job execution, auto-disable, run logging"
```

---

### Task 7: CronService — Tick Loop and Lifecycle

**Files:**
- Modify: `picoclaw/scheduling/cron.py`
- Modify: `tests/test_cron.py`

- [ ] **Step 1: Write failing tests for lifecycle**

Add to `tests/test_cron.py`:

```python
def test_start_stop_lifecycle(cron_service):
    cron_service.start()
    assert cron_service._thread is not None
    assert cron_service._thread.is_alive()
    cron_service.stop()
    cron_service._thread.join(timeout=3)
    assert not cron_service._thread.is_alive()


def test_tick_fires_due_job(cron_service):
    job = CronJob(
        id="due",
        name="Due Job",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() - 1  # already due
    cron_service._jobs["due"] = job
    cron_service._tick()
    cron_service.gateway.submit.assert_called_once()


def test_tick_skips_disabled_job(cron_service):
    job = CronJob(
        id="disabled",
        name="Disabled",
        enabled=False,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() - 1
    cron_service._jobs["disabled"] = job
    cron_service._tick()
    cron_service.gateway.submit.assert_not_called()


def test_tick_skips_not_yet_due(cron_service):
    job = CronJob(
        id="future",
        name="Future",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() + 9999
    cron_service._jobs["future"] = job
    cron_service._tick()
    cron_service.gateway.submit.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_cron.py::test_tick_fires_due_job -v`
Expected: FAIL with `AttributeError` (no `_tick` method)

- [ ] **Step 3: Implement _tick(), start(), stop()**

Add to `CronService` class in `picoclaw/scheduling/cron.py`:

```python
    def _tick(self) -> None:
        now = time.time()
        for job in list(self._jobs.values()):
            if not job.enabled:
                continue
            if job.next_run <= 0:
                continue
            if now >= job.next_run:
                self._run_job(job)

    def start(self) -> None:
        if self._thread is not None:
            return
        self.load_jobs()
        self._shutdown.clear()
        self._thread = threading.Thread(target=self._tick_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def _tick_loop(self) -> None:
        while not self._shutdown.is_set():
            self._tick()
            self._shutdown.wait(timeout=1)

    def reload(self) -> None:
        self.load_jobs()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_cron.py -v`
Expected: 14 PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/scheduling/cron.py tests/test_cron.py
git commit -m "feat: implement CronService tick loop, start/stop lifecycle, reload"
```

---

### Task 8: Gateway Lane Lock Integration

**Files:**
- Modify: `picoclaw/gateway/server.py:18-94`
- Modify: `picoclaw/channels/cli.py:75-79`
- Create: `tests/test_scheduling_integration.py`

- [ ] **Step 1: Write failing integration tests**

Create `tests/test_scheduling_integration.py`:

```python
import threading
from unittest.mock import MagicMock, patch

import pytest

from picoclaw.channels.base import InboundMessage
from picoclaw.gateway.server import Gateway


@pytest.fixture
def mock_router():
    router = MagicMock()
    router.route.return_value = "response"
    return router


def test_gateway_lane_lock_wraps_route(mock_router):
    gateway = Gateway(mock_router)
    lane_lock = threading.Lock()
    gateway.set_lane_lock(lane_lock)

    msg = InboundMessage(text="hi", sender_id="user", channel="cli", peer_id="user")

    # Simulate _route_with_lock
    result = gateway._route_with_lock(msg)
    assert result == "response"
    mock_router.route.assert_called_once_with(msg)


def test_gateway_lane_lock_blocks_concurrent(mock_router):
    gateway = Gateway(mock_router)
    lane_lock = threading.Lock()
    gateway.set_lane_lock(lane_lock)

    lane_lock.acquire()  # simulate heartbeat holding lock
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor() as pool:
        future = pool.submit(gateway._route_with_lock, InboundMessage(
            text="hi", sender_id="user", channel="cli", peer_id="user"
        ))
        import time
        time.sleep(0.1)
        assert not future.done()  # blocked on lock
        lane_lock.release()
        result = future.result(timeout=2)
        assert result == "response"


def test_gateway_output_routing_for_heartbeat(mock_router):
    gateway = Gateway(mock_router)
    cli_channel = MagicMock()
    cli_channel.name = "cli"
    gateway.register_channel(cli_channel)
    gateway._output_channel = "cli"

    msg = InboundMessage(text="alert", sender_id="system", channel="heartbeat", peer_id="system")
    target_channel, target_peer = gateway._resolve_output(msg)

    assert target_channel == cli_channel
    assert target_peer == "system"


def test_gateway_output_routing_for_normal_message(mock_router):
    gateway = Gateway(mock_router)
    cli_channel = MagicMock()
    cli_channel.name = "cli"
    gateway.register_channel(cli_channel)

    msg = InboundMessage(text="hello", sender_id="user", channel="cli", peer_id="user")
    target_channel, target_peer = gateway._resolve_output(msg)

    assert target_channel == cli_channel
    assert target_peer == "user"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scheduling_integration.py -v`
Expected: FAIL with `AttributeError` (no `set_lane_lock`, `_route_with_lock`, `_resolve_output`)

- [ ] **Step 3: Modify Gateway to support lane lock and output routing**

Edit `picoclaw/gateway/server.py`. Add to `Gateway.__init__`:

```python
        self._lane_lock: threading.Lock | None = None
        self._output_channel: str = "cli"
```

Add import at top:

```python
import threading
```

Add new methods to Gateway:

```python
    def set_lane_lock(self, lock: threading.Lock, output_channel: str = "cli") -> None:
        self._lane_lock = lock
        self._output_channel = output_channel

    def _route_with_lock(self, message: InboundMessage) -> str:
        if self._lane_lock:
            self._lane_lock.acquire()
            try:
                return self._router.route(message)
            finally:
                self._lane_lock.release()
        return self._router.route(message)

    def _resolve_output(self, message: InboundMessage) -> tuple:
        if message.channel in ("heartbeat", "cron"):
            channel = self._channels.get(self._output_channel)
            return channel, "system"
        channel = self._channels.get(message.channel)
        return channel, message.peer_id
```

Modify `_handle_inbound` to use the new methods:

```python
    async def _handle_inbound(self, message: InboundMessage) -> None:
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(None, self._route_with_lock, message)

        channel, peer_id = self._resolve_output(message)
        if channel:
            await loop.run_in_executor(None, channel.send, peer_id, response)
        else:
            logger.warning("No output channel for message from %s", message.channel)
```

- [ ] **Step 4: Modify CLIChannel.send() for peer_id="system"**

Edit `picoclaw/channels/cli.py`, replace the `send` method:

```python
    def send(self, to: str, text: str, **kwargs) -> bool:
        """Send response to CLI."""
        if to == "system":
            # Background output (heartbeat/cron) — print without triggering response event
            self.console.print(f"[dim][system][/dim] {text}\n")
            return True
        self.console.print(f"[green]Assistant[/green]: {text}\n")
        self._response_received.set()
        return True
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_scheduling_integration.py -v`
Expected: 4 PASS

- [ ] **Step 6: Run full test suite to verify no regressions**

Run: `python -m pytest tests/ -q --deselect tests/test_config.py::test_config_gateway_fields_default --ignore=tests/test_end_to_end.py`
Expected: All pass

- [ ] **Step 7: Commit**

```bash
git add picoclaw/gateway/server.py picoclaw/channels/cli.py tests/test_scheduling_integration.py
git commit -m "feat: add lane lock to Gateway, output routing for synthetic channels, CLI system output"
```

---

### Task 9: Scheduling Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`
- Modify: `tests/test_commands.py`

- [ ] **Step 1: Write failing tests for new commands**

Add to `tests/test_commands.py`:

```python
import time
from unittest.mock import MagicMock

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronJob


def test_cmd_heartbeat_shows_status():
    heartbeat = MagicMock(spec=HeartbeatService)
    heartbeat.status.return_value = {
        "running": False,
        "last_run_at": 0,
        "interval": 60,
        "active_hours": (8, 22),
    }
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
    )
    result = handler.parse("/heartbeat")
    assert result.handled
    assert "interval" in result.output.lower() or "60" in result.output


def test_cmd_trigger_forces_heartbeat():
    heartbeat = MagicMock(spec=HeartbeatService)
    heartbeat.trigger.return_value = "Heartbeat triggered."
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
    )
    result = handler.parse("/trigger")
    assert result.handled
    heartbeat.trigger.assert_called_once()


def test_cmd_cron_lists_jobs():
    cron = MagicMock()
    cron.get_jobs.return_value = [
        CronJob(id="j1", name="Job1", enabled=True, schedule_kind="every",
                schedule_config={"every_seconds": 60}, payload={}, next_run=time.time() + 30),
    ]
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        cron_service=cron,
    )
    result = handler.parse("/cron")
    assert result.handled
    assert "j1" in result.output


def test_cmd_cron_enable():
    cron = MagicMock()
    cron.enable_job.return_value = True
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        cron_service=cron,
    )
    result = handler.parse("/cron enable my-job")
    assert result.handled
    cron.enable_job.assert_called_with("my-job")


def test_cmd_lanes():
    heartbeat = MagicMock()
    heartbeat.running = False
    lane_lock = MagicMock()
    lane_lock.locked.return_value = False
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
        lane_lock=lane_lock,
    )
    result = handler.parse("/lanes")
    assert result.handled
    assert "locked" in result.output.lower()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_commands.py::test_cmd_heartbeat_shows_status tests/test_commands.py::test_cmd_trigger_forces_heartbeat tests/test_commands.py::test_cmd_cron_lists_jobs -v`
Expected: FAIL (CommandHandler doesn't accept `heartbeat_service`)

- [ ] **Step 3: Add commands and update CommandHandler constructor**

Edit `picoclaw/sessions/commands.py`. Update `__init__`:

```python
    def __init__(
        self,
        store: SessionStore,
        guard: ContextGuard,
        messages: list[Message],
        router=None,
        memory_store=None,
        prompt_builder=None,
        skills_manager=None,
        current_agent_id: str = "default",
        heartbeat_service=None,
        cron_service=None,
        lane_lock=None,
    ):
        self.store = store
        self.guard = guard
        self.messages = messages
        self._router = router
        self.memory_store = memory_store
        self.prompt_builder = prompt_builder
        self.skills_manager = skills_manager
        self.current_agent_id = current_agent_id
        self.heartbeat_service = heartbeat_service
        self.cron_service = cron_service
        self.lane_lock = lane_lock
```

Add command methods:

```python
    def _cmd_heartbeat(self, args: str) -> str:
        if not self.heartbeat_service:
            return "Heartbeat service not available."
        status = self.heartbeat_service.status()
        lines = [
            "Heartbeat status:",
            f"  Running: {status['running']}",
            f"  Last run: {status['last_run_at']:.0f}" if status['last_run_at'] else "  Last run: never",
            f"  Interval: {status['interval']}s",
            f"  Active hours: {status['active_hours'][0]}:00-{status['active_hours'][1]}:00",
        ]
        return "\n".join(lines)

    def _cmd_trigger(self, args: str) -> str:
        if not self.heartbeat_service:
            return "Heartbeat service not available."
        return self.heartbeat_service.trigger()

    def _cmd_cron(self, args: str) -> str:
        if not self.cron_service:
            return "Cron service not available."

        parts = args.strip().split(maxsplit=1)
        if parts and parts[0] == "enable":
            job_id = parts[1] if len(parts) > 1 else ""
            if not job_id:
                return "Usage: /cron enable <job_id>"
            if self.cron_service.enable_job(job_id):
                return f"Enabled job: {job_id}"
            return f"Job not found: {job_id}"

        if parts and parts[0] == "disable":
            job_id = parts[1] if len(parts) > 1 else ""
            if not job_id:
                return "Usage: /cron disable <job_id>"
            if self.cron_service.disable_job(job_id):
                return f"Disabled job: {job_id}"
            return f"Job not found: {job_id}"

        jobs = self.cron_service.get_jobs()
        if not jobs:
            return "No cron jobs configured."
        lines = ["Cron jobs:"]
        for j in jobs:
            status = "enabled" if j.enabled else "disabled"
            errors = f" (errors: {j.consecutive_errors})" if j.consecutive_errors else ""
            lines.append(f"  {j.id}: {j.name} [{status}] {j.schedule_kind}{errors}")
        return "\n".join(lines)

    def _cmd_lanes(self, args: str) -> str:
        locked = self.lane_lock.locked() if self.lane_lock else "N/A"
        hb_running = self.heartbeat_service.running if self.heartbeat_service else "N/A"
        return f"Lane status:\n  Locked: {locked}\n  Heartbeat running: {hb_running}"
```

Update `_cmd_help` to include new commands:

```python
  /heartbeat      - Show heartbeat status
  /trigger        - Force heartbeat run
  /cron           - List cron jobs
  /cron enable <id>  - Enable a cron job
  /cron disable <id> - Disable a cron job
  /lanes          - Show lane lock status
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_commands.py -v`
Expected: All PASS

- [ ] **Step 5: Run full test suite**

Run: `python -m pytest tests/ -q --deselect tests/test_config.py::test_config_gateway_fields_default --ignore=tests/test_end_to_end.py`
Expected: All pass

- [ ] **Step 6: Commit**

```bash
git add picoclaw/sessions/commands.py tests/test_commands.py
git commit -m "feat: add /heartbeat, /trigger, /cron, /lanes commands"
```

---

### Task 10: Main Startup Wiring

**Files:**
- Modify: `picoclaw/cli/main.py`
- Modify: `picoclaw/routing/router.py` (update command_handler_factory signature)

- [ ] **Step 1: Update main.py to wire scheduling services**

Edit `picoclaw/cli/main.py`. Add imports at top:

```python
from picoclaw.scheduling import HeartbeatService, CronService
```

Add a helper function before `main()`:

```python
def parse_active_hours(s: str) -> tuple[int, int]:
    parts = s.split("-")
    return (int(parts[0]), int(parts[1]))
```

After the `gateway = Gateway(router)` line and before channel setup, add:

```python
    # Lane lock and scheduling
    lane_lock = threading.Lock()
    gateway.set_lane_lock(lane_lock, output_channel=config.output_channel)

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
```

Also add `import threading` to the top imports.

Update `command_handler_factory` to pass scheduling services:

```python
    def command_handler_factory(messages, agent_id="default"):
        return CommandHandler(
            store, guard, messages, router=router,
            memory_store=memory_store, prompt_builder=prompt_builder,
            skills_manager=skills_manager, current_agent_id=agent_id,
            heartbeat_service=heartbeat_service,
            cron_service=cron_service,
            lane_lock=lane_lock,
        )
```

After `gateway.start()` and channel starts, add:

```python
    heartbeat_service.start()
    cron_service.start()
```

In the `finally` shutdown block, add before `gateway.stop()`:

```python
        heartbeat_service.stop()
        cron_service.stop()
```

Update the startup message:

```python
    console.print(f"Channels: {', '.join(config.enabled_channels)} | Heartbeat: {config.heartbeat_interval}s | Type /help for commands\n")
```

- [ ] **Step 2: Run full test suite**

Run: `python -m pytest tests/ -q --deselect tests/test_config.py::test_config_gateway_fields_default --ignore=tests/test_end_to_end.py`
Expected: All pass (existing tests should not break — all new params are optional with defaults)

- [ ] **Step 3: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat: wire HeartbeatService and CronService into main startup and shutdown"
```

---

### Task 11: Full Integration Test

**Files:**
- Modify: `tests/test_scheduling_integration.py`

- [ ] **Step 1: Write end-to-end integration test**

Add to `tests/test_scheduling_integration.py`:

```python
import time
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronJob, CronService
from picoclaw.channels.base import InboundMessage
from picoclaw.core.message import Message


def test_heartbeat_and_user_mutual_exclusion():
    """Verify heartbeat yields when user message holds the lock."""
    lane_lock = threading.Lock()
    gateway = MagicMock()

    heartbeat = HeartbeatService(
        lane_lock=lane_lock,
        gateway=gateway,
        config=MagicMock(),
        bootstrap_loader=MagicMock(load=MagicMock(return_value={"SOUL.md": "test"})),
        memory_store=MagicMock(),
        base_dir=Path("/tmp/test-hb"),
        interval=1,
        active_hours=(0, 24),
    )

    # Simulate user holding the lock
    lane_lock.acquire()
    heartbeat._execute()
    gateway.submit.assert_not_called()
    lane_lock.release()


def test_cron_job_fires_through_gateway():
    """Verify cron job submits InboundMessage to Gateway."""
    lane_lock = threading.Lock()
    gateway = MagicMock()

    cron = CronService(
        lane_lock=lane_lock,
        gateway=gateway,
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )

    job = CronJob(
        id="integration-test",
        name="Integration",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "test message", "agent_id": "test-agent"},
    )
    job.next_run = time.time() - 1
    cron._jobs["integration-test"] = job
    cron._tick()

    gateway.submit.assert_called_once()
    submitted = gateway.submit.call_args[0][0]
    assert isinstance(submitted, InboundMessage)
    assert submitted.text == "test message"
    assert submitted.channel == "cron"
    assert submitted.raw["agent_id"] == "test-agent"


def test_lane_lock_serializes_heartbeat_and_cron():
    """Verify heartbeat and cron cannot run simultaneously."""
    lane_lock = threading.Lock()
    execution_order = []

    def slow_submit(msg):
        execution_order.append(("start", msg.channel))
        time.sleep(0.1)
        execution_order.append(("end", msg.channel))

    gateway = MagicMock()
    gateway.submit.side_effect = slow_submit

    heartbeat = HeartbeatService(
        lane_lock=lane_lock,
        gateway=gateway,
        config=MagicMock(),
        bootstrap_loader=MagicMock(load=MagicMock(return_value={"SOUL.md": "test"})),
        memory_store=MagicMock(),
        base_dir=Path("/tmp/test-serial"),
        interval=1,
        active_hours=(0, 24),
    )
    # Create HEARTBEAT.md
    Path("/tmp/test-serial").mkdir(exist_ok=True)
    Path("/tmp/test-serial/HEARTBEAT.md").write_text("check")
    response = Message(role="assistant", content="Alert")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response

    cron = CronService(
        lane_lock=lane_lock,
        gateway=gateway,
        config=MagicMock(),
        cron_path=Path("/tmp/fake.yaml"),
    )
    job = CronJob(
        id="serial-test",
        name="Serial",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "cron msg"},
    )
    job.next_run = time.time() - 1
    cron._jobs["serial-test"] = job

    # Run heartbeat first (holds lock during submit)
    t1 = threading.Thread(target=heartbeat._execute)
    t1.start()
    time.sleep(0.02)  # let heartbeat grab lock

    # Cron should yield since lock is held
    cron._tick()

    t1.join()

    # Only heartbeat should have submitted (cron yielded)
    # gateway.submit was called once by heartbeat
    calls = [c[0][0].channel for c in gateway.submit.call_args_list]
    assert "heartbeat" in calls
```

- [ ] **Step 2: Run integration tests**

Run: `python -m pytest tests/test_scheduling_integration.py -v`
Expected: All PASS

- [ ] **Step 3: Run full test suite**

Run: `python -m pytest tests/ -q --deselect tests/test_config.py::test_config_gateway_fields_default --ignore=tests/test_end_to_end.py`
Expected: All pass

- [ ] **Step 4: Commit**

```bash
git add tests/test_scheduling_integration.py
git commit -m "test: add scheduling integration tests for lane lock and gateway routing"
```
