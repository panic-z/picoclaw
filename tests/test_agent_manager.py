import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from picoclaw.agents.manager import AgentManager
from picoclaw.agents.config import AgentConfig
from picoclaw.core.config import Config


@pytest.fixture
def global_config():
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    return config


@pytest.fixture
def mock_config():
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    return config


def test_agent_manager_default_agent(global_config):
    manager = AgentManager(global_config)
    config = manager.get_config("default")
    assert config is not None
    assert config.id == "default"


def test_agent_manager_add_agent(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna"))
    
    config = manager.get_config("luna")
    assert config is not None
    assert config.name == "Luna"


def test_agent_manager_list_agents(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna"))
    manager.add_agent(AgentConfig(id="sage", name="Sage"))
    
    agents = manager.list_agents()
    ids = [a.id for a in agents]
    assert "default" in ids
    assert "luna" in ids
    assert "sage" in ids


def test_agent_manager_load_from_yaml(global_config, tmp_path):
    yaml_content = """
agents:
  - id: luna
    name: Luna
    personality: Friendly helper
  - id: sage
    name: Sage
    provider: anthropic
    model: claude-sonnet-4-20250514
"""
    yaml_file = tmp_path / "agents.yaml"
    yaml_file.write_text(yaml_content)
    
    manager = AgentManager(global_config)
    manager.load_from_yaml(yaml_file)
    
    luna = manager.get_config("luna")
    assert luna.name == "Luna"
    assert luna.personality == "Friendly helper"
    
    sage = manager.get_config("sage")
    assert sage.provider == "anthropic"


def test_agent_manager_get_unknown_returns_none(global_config):
    manager = AgentManager(global_config)
    config = manager.get_config("nonexistent")
    assert config is None


def test_create_agent_loop_passes_prompt_builder(mock_config):
    from unittest.mock import MagicMock
    from picoclaw.agents.manager import AgentManager

    prompt_builder = MagicMock()
    manager = AgentManager(global_config=mock_config, prompt_builder=prompt_builder)
    loop = manager.create_agent_loop("default", tools=[], channel="feishu")

    assert loop.prompt_builder is prompt_builder
    assert loop.agent_id == "default"
    assert loop.channel == "feishu"


def test_create_agent_loop_default_channel(mock_config):
    from picoclaw.agents.manager import AgentManager
    manager = AgentManager(global_config=mock_config)
    loop = manager.create_agent_loop("default", tools=[])
    assert loop.channel == "cli"
