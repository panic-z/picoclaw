import threading
import concurrent.futures
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from picoclaw.channels.base import InboundMessage
from picoclaw.core.message import Message
from picoclaw.gateway.server import Gateway
from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronJob, CronService
from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT, LANE_CRON


@pytest.fixture
def mock_router():
    router = MagicMock()
    router.route.return_value = "response"
    return router


def test_gateway_with_command_queue_serializes_requests(mock_router):
    """Verify CommandQueue serializes requests through the main lane."""
    cq = CommandQueue()
    gateway = Gateway(mock_router, cq)

    msg = InboundMessage(text="hi", sender_id="user", channel="cli", peer_id="user")
    future = gateway.submit(msg)
    result = future.result(timeout=2)
    
    assert result == "response"
    mock_router.route.assert_called_once_with(msg)
    assert "main" in cq._lanes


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


def test_heartbeat_skips_when_already_running(tmp_path):
    """Verify heartbeat skips when already running."""
    command_queue = CommandQueue()
    gateway = MagicMock()
    output_channel = MagicMock()
    gateway._output_channel = "cli"
    gateway.get_channel.return_value = output_channel

    heartbeat = HeartbeatService(
        command_queue=command_queue,
        gateway=gateway,
        config=MagicMock(),
        bootstrap_loader=MagicMock(load=MagicMock(return_value={"SOUL.md": "test"})),
        memory_store=MagicMock(),
        base_dir=tmp_path,
        interval=1,
        active_hours=(0, 24),
    )

    # Simulate already running
    heartbeat.running = True

    heartbeat._execute()
    
    # No task enqueued
    lane = command_queue.get_or_create_lane(LANE_HEARTBEAT)
    assert lane.stats()["queued"] == 0


def test_cron_job_fires_through_gateway(tmp_path):
    """Verify cron job routes through router and sends output to channel."""
    command_queue = CommandQueue()
    gateway = MagicMock()
    output_channel = MagicMock()
    gateway._output_channel = "cli"
    gateway.get_channel.return_value = output_channel
    gateway._router = MagicMock()
    gateway._router.route.return_value = "cron response"

    cron = CronService(
        command_queue=command_queue,
        gateway=gateway,
        config=MagicMock(),
        cron_path=tmp_path / "fake.yaml",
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

    # Wait for async execution
    command_queue.wait_for_idle(LANE_CRON, timeout=2)

    gateway._router.route.assert_called_once()
    routed = gateway._router.route.call_args[0][0]
    assert isinstance(routed, InboundMessage)
    assert routed.text == "test message"
    assert routed.channel == "cron"
    assert routed.raw["agent_id"] == "test-agent"
    output_channel.send.assert_called_once_with("system", "cron response")


def test_heartbeat_uses_command_queue(tmp_path):
    """Verify heartbeat enqueues work to CommandQueue."""
    command_queue = CommandQueue()
    gateway = MagicMock()
    output_channel = MagicMock()
    gateway._output_channel = "cli"
    gateway.get_channel.return_value = output_channel

    # Setup heartbeat
    hb_dir = tmp_path / "hb"
    hb_dir.mkdir()
    (hb_dir / "HEARTBEAT.md").write_text("check")

    heartbeat = HeartbeatService(
        command_queue=command_queue,
        gateway=gateway,
        config=MagicMock(),
        bootstrap_loader=MagicMock(load=MagicMock(return_value={"SOUL.md": "test"})),
        memory_store=MagicMock(),
        base_dir=hb_dir,
        interval=1,
        active_hours=(0, 24),
    )
    response = Message(role="assistant", content="Alert")
    heartbeat._provider = MagicMock()
    heartbeat._provider.chat.return_value = response

    # Execute heartbeat
    heartbeat._execute()
    
    # Wait for task to complete
    command_queue.wait_for_idle(LANE_HEARTBEAT, timeout=2)

    # Heartbeat should have run and sent output
    output_channel.send.assert_called_once()
    assert "Alert" in output_channel.send.call_args[0][1]
