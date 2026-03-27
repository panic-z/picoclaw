# tests/test_config.py
import os
from unittest.mock import patch

import pytest

from picoclaw.core.config import Config, SafetyMode


def test_config_defaults():
    config = Config()
    assert config.provider == "anthropic"
    assert config.safety_mode == SafetyMode.NORMAL
    assert config.max_iterations == 20


def test_safety_mode_enum():
    assert SafetyMode.YOLO.value == "yolo"
    assert SafetyMode.NORMAL.value == "normal"
    assert SafetyMode.PARANOID.value == "paranoid"


def test_config_loads_plugins_dir(monkeypatch):
    monkeypatch.setenv("PICOCLAW_PLUGINS_DIR", "/tmp/my_plugins")
    config = Config.load()
    assert config.plugins_dir == "/tmp/my_plugins"


def test_config_loads_sessions_dir(monkeypatch):
    monkeypatch.setenv("PICOCLAW_SESSIONS_DIR", "/tmp/my_sessions")
    config = Config.load()
    assert config.sessions_dir == "/tmp/my_sessions"


def test_config_feishu_fields_default():
    with patch.dict(os.environ, {}, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
        config = Config.load()
    assert config.feishu_app_id is None
    assert config.feishu_app_secret is None
    assert config.feishu_webhook_port == 8080
    assert config.enabled_channels == ["cli"]


def test_config_feishu_from_env():
    env = {
        "FEISHU_APP_ID": "app123",
        "FEISHU_APP_SECRET": "secret456",
        "FEISHU_WEBHOOK_PORT": "9000",
        "PICOCLAW_CHANNELS": "cli,feishu",
    }
    with patch.dict(os.environ, env, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
        config = Config.load()
    assert config.feishu_app_id == "app123"
    assert config.feishu_app_secret == "secret456"
    assert config.feishu_webhook_port == 9000
    assert config.enabled_channels == ["cli", "feishu"]


def test_config_gateway_fields_default():
    with patch.dict(os.environ, {}, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
        config = Config.load()
    assert config.gateway_enabled is False
    assert config.gateway_port == 8765
    assert config.agents_file == ".picoclaw/agents.yaml"
    assert config.bindings_file == ".picoclaw/bindings.yaml"


def test_config_gateway_from_env():
    env = {
        "PICOCLAW_GATEWAY_ENABLED": "true",
        "PICOCLAW_GATEWAY_PORT": "9000",
        "PICOCLAW_AGENTS_FILE": "custom/agents.yaml",
        "PICOCLAW_BINDINGS_FILE": "custom/bindings.yaml",
    }
    with patch.dict(os.environ, env, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
        config = Config.load()
    assert config.gateway_enabled is True
    assert config.gateway_port == 9000
    assert config.agents_file == "custom/agents.yaml"
    assert config.bindings_file == "custom/bindings.yaml"


def test_intelligence_defaults():
    from picoclaw.core.config import Config
    config = Config()
    assert config.bootstrap_dir == ".picoclaw"
    assert config.memory_dir == ".picoclaw"
    assert config.skills_dirs == [".picoclaw/skills"]
    assert config.memory_top_k == 3
    assert config.memory_decay_rate == 0.01
    assert config.per_file_token_cap == 20000
    assert config.total_token_cap == 150000


def test_intelligence_from_env(monkeypatch):
    monkeypatch.setenv("PICOCLAW_BOOTSTRAP_DIR", "/custom/bootstrap")
    monkeypatch.setenv("PICOCLAW_MEMORY_TOP_K", "5")
    monkeypatch.setenv("PICOCLAW_MEMORY_DECAY_RATE", "0.05")
    from picoclaw.core.config import Config
    config = Config()
    config._load_from_env()
    assert config.bootstrap_dir == "/custom/bootstrap"
    assert config.memory_top_k == 5
    assert config.memory_decay_rate == pytest.approx(0.05)


def test_config_scheduling_fields_default():
    with patch.dict(os.environ, {}, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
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
    with patch.dict(os.environ, env, clear=True), \
         patch("picoclaw.core.config.load_dotenv"):
        config = Config.load()
    assert config.heartbeat_interval == 120
    assert config.heartbeat_active_hours == "6-23"
    assert config.cron_file == "/etc/picoclaw/cron.yaml"
    assert config.output_channel == "feishu"


def test_spawn_config_defaults():
    config = Config()
    assert config.spawn_max_per_parent == 5
    assert config.spawn_max_global == 8
    assert config.spawn_max_depth == 2


def test_spawn_config_from_env(monkeypatch):
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_PER_PARENT", "3")
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_GLOBAL", "10")
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_DEPTH", "4")
    config = Config.load()
    assert config.spawn_max_per_parent == 3
    assert config.spawn_max_global == 10
    assert config.spawn_max_depth == 4


def test_spawn_max_depth_capped_at_5(monkeypatch):
    monkeypatch.setenv("PICOCLAW_SPAWN_MAX_DEPTH", "99")
    config = Config.load()
    assert config.spawn_max_depth == 5
