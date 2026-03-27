import time
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from picoclaw.scheduling.cron import CronJob, CronService
from picoclaw.concurrency import CommandQueue, LANE_CRON


@pytest.fixture
def cron_service(tmp_path):
    gateway = MagicMock()
    output_channel = MagicMock()
    gateway._output_channel = "cli"
    gateway.get_channel.return_value = output_channel
    gateway._router = MagicMock()
    gateway._router.route.return_value = "response"
    command_queue = CommandQueue()
    svc = CronService(
        command_queue=command_queue,
        gateway=gateway,
        config=MagicMock(),
        cron_path=tmp_path / "cron.yaml",
    )
    svc._output_channel_mock = output_channel
    svc._command_queue = command_queue
    return svc


def test_compute_next_at_future():
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="at",
        schedule_config={"at": "2099-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(command_queue=CommandQueue(), gateway=MagicMock(),
                       config=MagicMock(), cron_path=Path("/tmp/fake.yaml"))
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now


def test_compute_next_at_past():
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="at",
        schedule_config={"at": "2000-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(command_queue=CommandQueue(), gateway=MagicMock(),
                       config=MagicMock(), cron_path=Path("/tmp/fake.yaml"))
    result = svc._compute_next(job, time.time())
    assert result == 0.0


def test_compute_next_every():
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 3600},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(command_queue=CommandQueue(), gateway=MagicMock(),
                       config=MagicMock(), cron_path=Path("/tmp/fake.yaml"))
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now
    assert result <= now + 3600


def test_compute_next_cron_expression():
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="cron",
        schedule_config={"expr": "* * * * *"},
        payload={"kind": "agent_turn", "message": "hello"},
    )
    svc = CronService(command_queue=CommandQueue(), gateway=MagicMock(),
                       config=MagicMock(), cron_path=Path("/tmp/fake.yaml"))
    now = time.time()
    result = svc._compute_next(job, now)
    assert result > now
    assert result <= now + 60


# Task 6 tests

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


def test_run_job_routes_and_sends_output(cron_service):
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something", "agent_id": "default"},
    )
    cron_service._run_job(job)
    # Wait for async execution
    cron_service._command_queue.wait_for_idle(LANE_CRON, timeout=2)
    cron_service.gateway._router.route.assert_called_once()
    routed = cron_service.gateway._router.route.call_args[0][0]
    assert routed.text == "do something"
    assert routed.channel == "cron"
    assert routed.raw["agent_id"] == "default"
    cron_service._output_channel_mock.send.assert_called_once_with("system", "response")


def test_run_job_yields_when_already_running(cron_service):
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
    )
    cron_service._jobs["test"] = job
    # Simulate job already running
    cron_service._running_jobs.add("test")
    try:
        cron_service._run_job(job)
        cron_service.gateway._router.route.assert_not_called()
    finally:
        cron_service._running_jobs.discard("test")


def test_auto_disable_after_consecutive_errors(cron_service):
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
        consecutive_errors=4,
    )
    cron_service._jobs["test"] = job
    cron_service.gateway._router.route.side_effect = Exception("fail")
    cron_service._run_job(job)
    cron_service._command_queue.wait_for_idle(LANE_CRON, timeout=2)
    assert job.consecutive_errors == 5
    assert job.enabled is False


def test_successful_run_resets_errors(cron_service):
    job = CronJob(
        id="test", name="Test", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "do something"},
        consecutive_errors=3,
    )
    cron_service._jobs["test"] = job  # Must be in _jobs dict for update to work
    cron_service._run_job(job)
    cron_service._command_queue.wait_for_idle(LANE_CRON, timeout=2)
    assert cron_service._jobs["test"].consecutive_errors == 0


def test_at_job_auto_disables_after_firing(cron_service):
    job = CronJob(
        id="once", name="Once", enabled=True,
        schedule_kind="at", schedule_config={"at": "2000-01-01T00:00:00"},
        payload={"kind": "agent_turn", "message": "one-shot"},
    )
    cron_service._jobs["once"] = job  # Must be in _jobs dict for update to work
    cron_service._run_job(job)
    cron_service._command_queue.wait_for_idle(LANE_CRON, timeout=2)
    assert cron_service._jobs["once"].enabled is False


# Task 7 tests

def test_start_stop_lifecycle(cron_service):
    cron_service.start()
    thread = cron_service._thread
    assert thread is not None
    assert thread.is_alive()
    cron_service.stop()
    thread.join(timeout=3)
    assert not thread.is_alive()


def test_tick_fires_due_job(cron_service):
    job = CronJob(
        id="due", name="Due Job", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() - 1
    cron_service._jobs["due"] = job
    cron_service._tick()
    cron_service._command_queue.wait_for_idle(LANE_CRON, timeout=2)
    cron_service.gateway._router.route.assert_called_once()


def test_tick_skips_disabled_job(cron_service):
    job = CronJob(
        id="disabled", name="Disabled", enabled=False,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() - 1
    cron_service._jobs["disabled"] = job
    cron_service._tick()
    cron_service.gateway._router.route.assert_not_called()


def test_tick_skips_not_yet_due(cron_service):
    job = CronJob(
        id="future", name="Future", enabled=True,
        schedule_kind="every", schedule_config={"every_seconds": 60},
        payload={"kind": "agent_turn", "message": "tick"},
    )
    job.next_run = time.time() + 9999
    cron_service._jobs["future"] = job
    cron_service._tick()
    cron_service.gateway._router.route.assert_not_called()
