# tests/test_cron_concurrency.py
import pytest
import time
from unittest.mock import MagicMock, patch
from pathlib import Path

from picoclaw.scheduling.cron import CronService, CronJob
from picoclaw.concurrency import CommandQueue, LANE_CRON


def test_cron_skips_when_job_already_running(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    gateway._router = MagicMock()
    gateway._router.route.return_value = "response"
    config = MagicMock()

    svc = CronService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        cron_path=tmp_path / "cron.yaml",
    )

    # Create a test job
    job = CronJob(
        id="test",
        name="Test Job",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"message": "test"},
        next_run=time.time() - 1,  # Due now
    )
    svc._jobs["test"] = job

    # Simulate job already running
    svc._running_jobs.add("test")

    # Should skip
    svc._run_job(job)

    # No task enqueued (job was already running)
    lane = cq.get_or_create_lane(LANE_CRON)
    assert lane.stats()["queued"] == 0
    gateway._router.route.assert_not_called()


def test_cron_enqueues_when_idle(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    gateway._router = MagicMock()
    gateway._router.route.return_value = "response"
    config = MagicMock()

    svc = CronService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        cron_path=tmp_path / "cron.yaml",
    )

    # Create a test job
    job = CronJob(
        id="test",
        name="Test Job",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"message": "test"},
        next_run=time.time() - 1,
    )
    svc._jobs["test"] = job

    svc._run_job(job)

    # Wait for task to complete
    cq.wait_for_idle(LANE_CRON, timeout=2)

    # Router was called
    gateway._router.route.assert_called_once()


def test_cron_job_error_handling_via_queue(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    gateway._router = MagicMock()
    gateway._router.route.side_effect = Exception("test error")
    config = MagicMock()

    svc = CronService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        cron_path=tmp_path / "cron.yaml",
    )

    job = CronJob(
        id="test",
        name="Test Job",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"message": "test"},
        consecutive_errors=0,
    )
    svc._jobs["test"] = job

    svc._run_job(job)
    cq.wait_for_idle(LANE_CRON, timeout=2)

    # Error was recorded
    assert job.consecutive_errors == 1


def test_cron_uses_delivery_queue_when_available(tmp_path):
    cq = CommandQueue()
    gateway = MagicMock()
    gateway._router = MagicMock()
    gateway._router.route.return_value = "response"
    gateway._output_channel = "cli"  # Set output channel
    config = MagicMock()
    delivery_queue = MagicMock()

    svc = CronService(
        command_queue=cq,
        gateway=gateway,
        config=config,
        cron_path=tmp_path / "cron.yaml",
        delivery_queue=delivery_queue,
    )

    job = CronJob(
        id="test",
        name="Test Job",
        enabled=True,
        schedule_kind="every",
        schedule_config={"every_seconds": 60},
        payload={"message": "test"},
    )
    svc._jobs["test"] = job

    svc._run_job(job)
    cq.wait_for_idle(LANE_CRON, timeout=2)

    delivery_queue.enqueue.assert_called_once_with("cli", "system", "response")
