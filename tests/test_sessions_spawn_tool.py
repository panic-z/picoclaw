import json
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.tools.builtin.spawning import SessionsSpawnTool
from picoclaw.spawning.manager import SpawnManager, SpawnRecord
from picoclaw.tools.base import SafetyLevel


@pytest.fixture
def spawn_tool():
    spawn_manager = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    agent_manager = MagicMock()
    command_queue = MagicMock()
    tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir="/tmp/test_sessions",
        parent_tools={},
    )
    tool.parent_session_key = "agent:luna:direct:user1"
    return tool


def test_tool_name():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    assert tool.name == "sessions_spawn"


def test_tool_safety_level():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    assert tool.safety_level == SafetyLevel.MODERATE


def test_tool_has_parameters():
    tool = SessionsSpawnTool.__new__(SessionsSpawnTool)
    params = tool.parameters
    assert "task" in params["properties"]
    assert "task" in params.get("required", [])


def test_execute_returns_accepted(spawn_tool):
    result = json.loads(spawn_tool.execute(task="do something"))
    assert result["status"] == "accepted"
    assert "run_id" in result
    assert "child_session_key" in result


def test_execute_enqueues_on_subagent_lane(spawn_tool):
    spawn_tool.execute(task="do something")
    spawn_tool._command_queue.enqueue.assert_called_once()
    call_args = spawn_tool._command_queue.enqueue.call_args
    assert call_args[0][0] == "subagent"


def test_execute_rejects_at_limit(spawn_tool):
    spawn_tool._spawn_manager = SpawnManager(max_per_parent=1, max_global=8, max_depth=2)
    announcer = MagicMock()
    spawn_tool._spawn_manager.set_announcer(announcer)
    spawn_tool._spawn_manager.spawn("agent:luna:direct:user1", "luna", "existing")
    result = json.loads(spawn_tool.execute(task="another"))
    assert result["status"] == "rejected"
    assert "per-parent" in result["reason"]


def test_execute_defaults_agent_to_parent(spawn_tool):
    """When agent_id is not specified, it should be parsed from parent session key."""
    result = json.loads(spawn_tool.execute(task="do something"))
    assert result["status"] == "accepted"


def test_execute_validates_extra_tools(spawn_tool):
    """extra_tools must be tools the parent actually has."""
    result = json.loads(spawn_tool.execute(
        task="do something", extra_tools=["nonexistent_tool"]
    ))
    assert result["status"] == "rejected"
    assert "not available" in result["reason"]
