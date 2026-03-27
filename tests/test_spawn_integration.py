import json
import time
import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path

from picoclaw.core.config import Config, SafetyMode
from picoclaw.core.message import Message
from picoclaw.channels.base import InboundMessage
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.concurrency.queue import CommandQueue, LANE_SUBAGENT
from picoclaw.routing.binding import BindingTable, Binding
from picoclaw.routing.router import Router
from picoclaw.sessions import SessionStore
from picoclaw.gateway.server import Gateway
from picoclaw.spawning import SpawnManager, Announcer
from picoclaw.tools.builtin.spawning import SessionsSpawnTool


class MockProvider:
    """Mock LLM provider that returns canned responses."""
    def __init__(self, responses=None):
        self._responses = responses or ["Mock response"]
        self._call_count = 0

    def chat(self, messages, tools):
        idx = min(self._call_count, len(self._responses) - 1)
        self._call_count += 1
        return Message(role="assistant", content=self._responses[idx])

    def chat_stream(self, messages, tools):
        raise NotImplementedError


@pytest.fixture
def spawn_system(tmp_path):
    """Set up a complete spawn system with mock provider."""
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    config.safety_mode = SafetyMode.YOLO

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()

    store = SessionStore(sessions_dir)
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna"))

    # Mock provider
    mock_provider = MockProvider(["Child completed the task.", "Summary: task done."])
    agent_manager._providers["openai:gpt-4"] = mock_provider

    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))

    command_queue = CommandQueue()
    command_queue.set_concurrency(LANE_SUBAGENT, 4)

    spawn_manager = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)

    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(
            parse=MagicMock(return_value=MagicMock(handled=False))
        ),
    )

    gateway = Gateway(router, command_queue)

    announcer = Announcer(gateway)
    spawn_manager.set_announcer(announcer)

    spawn_tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir=str(sessions_dir),
        parent_tools={},
    )
    spawn_tool.parent_session_key = "agent:luna:direct:user1"

    return {
        "spawn_tool": spawn_tool,
        "spawn_manager": spawn_manager,
        "command_queue": command_queue,
        "store": store,
        "sessions_dir": sessions_dir,
        "gateway": gateway,
        "router": router,
    }


def test_spawn_creates_child_session(spawn_system):
    """Spawning should create a child session in the subagent subdirectory."""
    tool = spawn_system["spawn_tool"]
    result = json.loads(tool.execute(task="research something"))
    assert result["status"] == "accepted"

    # Wait for child to complete
    spawn_system["command_queue"].wait_for_idle(LANE_SUBAGENT, timeout=5)

    # Check child session was created
    subagent_dir = spawn_system["sessions_dir"] / "subagent"
    assert subagent_dir.exists()


def test_spawn_announces_result(spawn_system):
    """Child completion should trigger an announce via Gateway."""
    tool = spawn_system["spawn_tool"]
    gateway = spawn_system["gateway"]
    gateway.submit = MagicMock(return_value=MagicMock())

    result = json.loads(tool.execute(task="research something"))
    assert result["status"] == "accepted"

    # Wait for child to complete
    spawn_system["command_queue"].wait_for_idle(LANE_SUBAGENT, timeout=5)

    # Verify gateway.submit was called with announce message
    assert gateway.submit.called
    announce_msg = gateway.submit.call_args[0][0]
    assert announce_msg.channel == "internal"
    assert announce_msg.target_session_key == "agent:luna:direct:user1"
    assert "completed" in announce_msg.text


def test_spawn_respects_per_parent_limit(spawn_system):
    """Should reject spawn when per-parent limit is reached."""
    tool = spawn_system["spawn_tool"]
    tool._spawn_manager = SpawnManager(max_per_parent=1, max_global=8, max_depth=2)
    announcer = MagicMock()
    tool._spawn_manager.set_announcer(announcer)

    # First spawn succeeds
    r1 = json.loads(tool.execute(task="task1"))
    assert r1["status"] == "accepted"

    # Second spawn rejected
    r2 = json.loads(tool.execute(task="task2"))
    assert r2["status"] == "rejected"


def test_spawn_hierarchical_session_key(spawn_system):
    """Child session key should be hierarchical."""
    tool = spawn_system["spawn_tool"]
    result = json.loads(tool.execute(task="research"))
    assert result["child_session_key"].startswith("agent:luna:direct:user1:subagent:")
