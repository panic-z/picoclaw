# tests/test_monitor_integration.py
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from picoclaw.events import Event, EventBus, Priority
from picoclaw.monitors.base import FeedMonitor
from picoclaw.monitors.runner import MonitorRunner
from picoclaw.monitors.config import MonitorConfig, build_monitors_from_config


class TestMonitorConfig:
    def test_load_empty_file(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text("")
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        assert cfg.monitors_config == {}

    def test_load_missing_file(self, tmp_path):
        cfg = MonitorConfig(tmp_path / "monitors.yaml")
        cfg.load()
        assert cfg.monitors_config == {}

    def test_load_rss_config(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: true\n"
            "    interval: 300\n"
            "    feeds:\n"
            "      - url: https://example.com/feed\n"
            "        label: test\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        assert cfg.monitors_config["rss"]["enabled"] is True
        assert cfg.monitors_config["rss"]["interval"] == 300

    def test_build_monitors_rss(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: true\n"
            "    feeds:\n"
            "      - url: https://example.com/feed\n"
            "        label: test\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        monitors = build_monitors_from_config(cfg)
        assert any(m.name == "rss" for m in monitors)

    def test_build_monitors_skips_disabled(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: false\n"
            "    feeds: []\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        monitors = build_monitors_from_config(cfg)
        assert not any(m.name == "rss" for m in monitors)


class TestMonitorRunnerIntegration:
    def test_runner_publishes_events_to_bus(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class SimpleMonitor(FeedMonitor):
            name = "simple"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                return [Event(type="simple.event", source="simple", payload={})]

        m = SimpleMonitor()
        runner.register(m)
        runner._poll_monitor(m)
        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "simple.event"
