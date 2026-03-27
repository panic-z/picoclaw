import time
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.core.message import Message
from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT


@pytest.fixture
def tmp_base(tmp_path):
    return tmp_path


@pytest.fixture
def heartbeat(tmp_base):
    gateway = MagicMock()
    output_channel = MagicMock()
    gateway._output_channel = "cli"
    gateway.get_channel.return_value = output_channel
    command_queue = CommandQueue()
    hb = HeartbeatService(
        command_queue=command_queue,
        gateway=gateway,
        config=MagicMock(),
        bootstrap_loader=MagicMock(),
        memory_store=MagicMock(),
        base_dir=tmp_base,
        interval=60,
        active_hours=(8, 22),
    )
    hb._output_channel_mock = output_channel
    hb._command_queue = command_queue  # Store for test access
    return hb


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


def test_execute_suppresses_heartbeat_ok(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="HEARTBEAT_OK")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()
    heartbeat._command_queue.wait_for_idle(LANE_HEARTBEAT, timeout=2)

    heartbeat._output_channel_mock.send.assert_not_called()


def test_execute_suppresses_duplicate(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="Something important")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()  # first call, sends
    heartbeat._command_queue.wait_for_idle(LANE_HEARTBEAT, timeout=2)
    heartbeat._execute()  # second call, duplicate, suppresses
    heartbeat._command_queue.wait_for_idle(LANE_HEARTBEAT, timeout=2)

    assert heartbeat._output_channel_mock.send.call_count == 1


def test_execute_submits_meaningful_output(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    heartbeat.bootstrap_loader.load.return_value = {"SOUL.md": "Be helpful"}
    response_msg = Message(role="assistant", content="Alert: disk full")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response_msg

    heartbeat._execute()
    heartbeat._command_queue.wait_for_idle(LANE_HEARTBEAT, timeout=2)

    heartbeat._output_channel_mock.send.assert_called_once()
    call_args = heartbeat._output_channel_mock.send.call_args
    assert call_args[0][0] == "system"
    assert "Alert: disk full" in call_args[0][1]


def test_execute_skips_when_already_running(heartbeat, tmp_base):
    (tmp_base / "HEARTBEAT.md").write_text("Check status")
    # Simulate already running
    heartbeat.running = True

    heartbeat._execute()

    # No task enqueued because _running was already True
    lane = heartbeat._command_queue.get_or_create_lane(LANE_HEARTBEAT)
    assert lane.stats()["queued"] == 0


def test_start_stop_lifecycle(heartbeat, tmp_base):
    # No HEARTBEAT.md, so should_run will fail, loop just sleeps
    heartbeat.start()
    thread = heartbeat._thread
    assert thread is not None
    assert thread.is_alive()
    heartbeat.stop()
    thread.join(timeout=3)
    assert not thread.is_alive()
