import pytest
from picoclaw.agents.config import AgentConfig


def test_agent_config_required_fields():
    config = AgentConfig(id="luna", name="Luna")
    assert config.id == "luna"
    assert config.name == "Luna"
    assert config.personality == ""
    assert config.provider == ""
    assert config.model == ""
    assert config.dm_scope == "per-peer"


def test_agent_config_system_prompt_basic():
    config = AgentConfig(id="luna", name="Luna")
    prompt = config.system_prompt()
    assert "You are Luna." in prompt


def test_agent_config_system_prompt_with_personality():
    config = AgentConfig(
        id="sage",
        name="Sage",
        personality="You are precise and technical."
    )
    prompt = config.system_prompt()
    assert "You are Sage." in prompt
    assert "precise and technical" in prompt


def test_agent_config_all_fields():
    config = AgentConfig(
        id="sage",
        name="Sage",
        personality="Technical expert",
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        dm_scope="per-channel-peer",
        tools=["shell", "files"],
    )
    assert config.provider == "anthropic"
    assert config.dm_scope == "per-channel-peer"
    assert config.tools == ["shell", "files"]
