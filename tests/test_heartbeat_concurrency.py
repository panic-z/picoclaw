# tests/test_heartbeat_concurrency.py
import pytest
import time
from unittest.mock import MagicMock, patch
from pathlib import Path

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT


def test_heartbeat_skips_when_already_running(tmp_path):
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

    # Simulate already running
    svc.running = True

    # Should skip
    svc._execute()

    # No task enqueued
    lane = cq.get_or_create_lane(LANE_HEARTBEAT)
    assert lane.stats()["queued"] == 0


def test_heartbeat_enqueues_when_idle(tmp_path):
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

    # Mock provider to avoid actual API call
    with patch.object(svc, '_create_provider') as mock_create:
        mock_provider = MagicMock()
        mock_provider.chat.return_value = MagicMock(content="HEARTBEAT_OK")
        mock_create.return_value = mock_provider

        svc._execute()

        # Wait for task to complete
        cq.wait_for_idle(LANE_HEARTBEAT, timeout=2)

        # Provider was called
        mock_provider.chat.assert_called_once()
