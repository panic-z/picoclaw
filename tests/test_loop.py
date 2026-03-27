import pytest
from unittest.mock import MagicMock

from picoclaw.core.loop import AgentLoop, MaxIterationsError
from picoclaw.core import Config, SafetyMode, Message, ToolCall
from picoclaw.providers.base import LLMProvider, StreamChunk
from picoclaw.tools.builtin.shell import shell


class MockProvider(LLMProvider):
    def __init__(self, responses: list[Message]):
        self.responses = responses
        self.call_count = 0

    def chat(self, messages, tools):
        resp = self.responses[self.call_count]
        self.call_count += 1
        return resp

    def chat_stream(self, messages, tools):
        yield StreamChunk(is_final=True)


def test_simple_conversation():
    provider = MockProvider([
        Message(role="assistant", content="Hello!")
    ])
    config = Config()
    loop = AgentLoop(config, provider)
    result = loop.run("Hi")
    assert result == "Hello!"


@pytest.fixture
def mock_provider():
    return MagicMock(spec=LLMProvider)


def test_tool_execution():
    provider = MockProvider([
        Message(role="assistant", content=None, tool_calls=[
            ToolCall(id="1", name="shell", arguments={"command": "echo test"})
        ]),
        Message(role="assistant", content="Done!")
    ])
    config = Config(safety_mode=SafetyMode.YOLO)
    loop = AgentLoop(config, provider)
    loop.register_tool(shell)
    result = loop.run("Run echo")
    assert result == "Done!"
    assert provider.call_count == 2


def test_loop_rebuilds_system_prompt_each_turn(mock_provider):
    """When prompt_builder is set, system prompt updates on every run() call."""
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.config import Config

    config = Config()
    config.system_prompt = ""

    call_count = {"n": 0}

    prompt_builder = MagicMock()
    def build_side_effect(**kwargs):
        call_count["n"] += 1
        return f"prompt-turn-{call_count['n']}"
    prompt_builder.build.side_effect = build_side_effect

    mock_provider.chat.return_value = MagicMock(content="ok", tool_calls=None)

    loop = AgentLoop(
        config=config,
        provider=mock_provider,
        prompt_builder=prompt_builder,
        agent_id="luna",
        channel="cli",
    )
    loop.run("first message")
    loop.run("second message")

    assert prompt_builder.build.call_count == 2
    assert loop.messages[0].content == "prompt-turn-2"


def test_loop_without_prompt_builder_uses_config_system_prompt(mock_provider):
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.config import Config

    config = Config()
    config.system_prompt = "Static system prompt"

    mock_provider.chat.return_value = MagicMock(content="ok", tool_calls=None)

    loop = AgentLoop(config=config, provider=mock_provider)
    loop.run("hello")

    assert loop.messages[0].role == "system"
    assert loop.messages[0].content == "Static system prompt"
