# tests/test_concurrency_integration.py
"""Integration test for the complete concurrency system."""
import pytest
import time
from unittest.mock import MagicMock, patch
from pathlib import Path
from concurrent.futures import Future

from picoclaw.concurrency import CommandQueue, LaneQueue, LANE_MAIN, LANE_CRON, LANE_HEARTBEAT
from picoclaw.gateway import Gateway
from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronService
from picoclaw.channels.base import InboundMessage


class TestConcurrencySystemIntegration:
    """Test the complete concurrency system working together."""

    def test_gateway_routes_through_main_lane(self):
        """Gateway should route messages through LANE_MAIN."""
        router = MagicMock()
        router.route.return_value = "response"
        cq = CommandQueue()
        gateway = Gateway(router, cq)
        
        msg = InboundMessage(
            text="hello", sender_id="user", channel="cli",
            account_id="acc", peer_id="peer", raw={}
        )
        
        future = gateway.submit(msg)
        result = future.result(timeout=2)
        
        assert result == "response"
        assert LANE_MAIN in cq._lanes
        router.route.assert_called_once()

    def test_heartbeat_uses_heartbeat_lane(self, tmp_path):
        """HeartbeatService should use LANE_HEARTBEAT."""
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
        
        with patch.object(svc, '_create_provider') as mock_create:
            mock_provider = MagicMock()
            mock_provider.chat.return_value = MagicMock(content="HEARTBEAT_OK")
            mock_create.return_value = mock_provider
            
            svc._execute()
            cq.wait_for_idle(LANE_HEARTBEAT, timeout=2)
        
        assert LANE_HEARTBEAT in cq._lanes

    def test_cron_uses_cron_lane(self, tmp_path):
        """CronService should use LANE_CRON."""
        cq = CommandQueue()
        gateway = MagicMock()
        gateway._router = MagicMock()
        gateway._router.route.return_value = "response"
        config = MagicMock()
        
        from picoclaw.scheduling.cron import CronJob
        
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
            next_run=time.time() - 1,
        )
        svc._jobs["test"] = job
        
        svc._run_job(job)
        cq.wait_for_idle(LANE_CRON, timeout=2)
        
        assert LANE_CRON in cq._lanes

    def test_lanes_are_independent(self):
        """Work in different lanes should not block each other."""
        cq = CommandQueue()
        
        results = []
        
        def slow_main():
            time.sleep(0.2)
            results.append("main")
            return "main"
        
        def fast_cron():
            results.append("cron")
            return "cron"
        
        # Start slow main task
        main_future = cq.enqueue(LANE_MAIN, slow_main)
        
        # Immediately start fast cron task
        cron_future = cq.enqueue(LANE_CRON, fast_cron)
        
        # Cron should complete first
        cron_result = cron_future.result(timeout=2)
        assert cron_result == "cron"
        assert "cron" in results
        
        # Main completes later
        main_result = main_future.result(timeout=2)
        assert main_result == "main"

    def test_generation_reset_affects_all_lanes(self):
        """reset_all() should increment generation on all lanes."""
        cq = CommandQueue()
        cq.get_or_create_lane(LANE_MAIN)
        cq.get_or_create_lane(LANE_CRON)
        cq.get_or_create_lane(LANE_HEARTBEAT)
        
        cq.reset_all()
        
        for lane_name in [LANE_MAIN, LANE_CRON, LANE_HEARTBEAT]:
            assert cq._lanes[lane_name]._generation == 1

    def test_all_stats_returns_all_lanes(self):
        """all_stats() should return stats for all created lanes."""
        cq = CommandQueue()
        cq.get_or_create_lane(LANE_MAIN)
        cq.get_or_create_lane(LANE_CRON)
        
        stats = cq.all_stats()
        
        assert len(stats) == 2
        names = [s["name"] for s in stats]
        assert LANE_MAIN in names
        assert LANE_CRON in names
