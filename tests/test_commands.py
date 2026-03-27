import tempfile
from pathlib import Path
from unittest.mock import Mock

from picoclaw.sessions.commands import CommandHandler, CommandResult
from picoclaw.sessions.store import SessionStore
from picoclaw.sessions.guard import ContextGuard
from picoclaw.sessions.tokens import TokenCounter
from picoclaw.core.message import Message


def test_parse_non_command():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("Hello, how are you?")

        assert result.handled is False


def test_cmd_new():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/new test-project")

        assert result.handled is True
        assert "test-project" in result.output


def test_cmd_list():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("project-a")
        store.create_session("project-b")

        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/list")

        assert result.handled is True
        assert "project-a" in result.output
        assert "project-b" in result.output


def test_cmd_help():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/help")

        assert result.handled is True
        assert "/new" in result.output
        assert "/switch" in result.output


def test_cmd_context():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("test")

        counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
        guard = ContextGuard(counter, Mock())
        messages = [Message(role="user", content="Hello world")]

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/context")

        assert result.handled is True
        assert "tokens" in result.output.lower()


def test_cmd_delete():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("to-delete")
        store.create_session("keep")

        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/delete to-delete")

        assert result.handled is True
        sessions = store.list_sessions()
        names = [s.name for s in sessions]
        assert "to-delete" not in names


def test_cmd_rename():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("old-name")

        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/rename new-name")

        assert result.handled is True
        sessions = store.list_sessions()
        names = [s.name for s in sessions]
        assert "new-name" in names


def test_cmd_export():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("export-test")
        store.load_session(session_id)

        messages = [Message(role="user", content="Test message")]
        store.save_turn(messages)

        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/export")

        assert result.handled is True
        assert "Test message" in result.output


def test_cmd_agents_no_router():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/agents")

        assert result.handled is True
        assert "not available" in result.output


def test_cmd_bindings_no_router():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/bindings")

        assert result.handled is True
        assert "not available" in result.output


def test_cmd_route_no_router():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        guard = ContextGuard(counter, Mock())
        messages: list[Message] = []

        handler = CommandHandler(store, guard, messages)
        result = handler.parse("/route cli user1")

        assert result.handled is True
        assert "not available" in result.output


import pytest


@pytest.fixture
def handler_with_memory(tmp_path):
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.memory.store import MemoryStore
    from picoclaw.sessions.store import SessionStore
    from picoclaw.sessions.guard import ContextGuard
    from picoclaw.sessions.tokens import TokenCounter

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)
    memory_store = MemoryStore(base_dir=tmp_path)
    messages = []
    return CommandHandler(
        store=store, guard=guard, messages=messages,
        memory_store=memory_store, current_agent_id="default"
    )


def test_cmd_remember_saves_memory(handler_with_memory):
    result = handler_with_memory.parse("/remember User's name is Alice")
    assert result.handled
    assert "mem_" in result.output


def test_cmd_remember_requires_args(handler_with_memory):
    result = handler_with_memory.parse("/remember")
    assert result.handled
    assert "Usage" in result.output


def test_cmd_recall_finds_memories(handler_with_memory):
    handler_with_memory.parse("/remember User loves Rust")
    result = handler_with_memory.parse("/recall Rust")
    assert result.handled


def test_cmd_recall_requires_args(handler_with_memory):
    result = handler_with_memory.parse("/recall")
    assert "Usage" in result.output


def test_cmd_memories_lists_recent(handler_with_memory):
    handler_with_memory.parse("/remember fact one")
    handler_with_memory.parse("/remember fact two")
    result = handler_with_memory.parse("/memories")
    assert result.handled
    assert "mem_" in result.output


def test_cmd_forget_deletes_memory(handler_with_memory):
    add_result = handler_with_memory.parse("/remember Temporary fact")
    # Extract mem_id from "Remembered (mem_xxxxxxxx): ..."
    mem_id = add_result.output.split("(")[1].split(")")[0]
    forget_result = handler_with_memory.parse(f"/forget {mem_id}")
    assert forget_result.handled
    assert "Deleted" in forget_result.output


def test_cmd_forget_not_found(handler_with_memory):
    result = handler_with_memory.parse("/forget mem_00000000")
    assert "not found" in result.output.lower()


def test_cmd_skills_no_manager(tmp_path):
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.sessions.store import SessionStore
    from picoclaw.sessions.guard import ContextGuard
    from picoclaw.sessions.tokens import TokenCounter
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/skills")
    assert result.handled
    assert "not available" in result.output


def test_cmd_prompt_no_builder(tmp_path):
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.sessions.store import SessionStore
    from picoclaw.sessions.guard import ContextGuard
    from picoclaw.sessions.tokens import TokenCounter
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/prompt")
    assert result.handled
    assert "not available" in result.output


def test_cmd_bootstrap_no_builder(tmp_path):
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.sessions.store import SessionStore
    from picoclaw.sessions.guard import ContextGuard
    from picoclaw.sessions.tokens import TokenCounter
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/bootstrap")
    assert result.handled
    assert "not available" in result.output


def test_cmd_help_includes_new_commands(handler_with_memory):
    result = handler_with_memory.parse("/help")
    assert "/remember" in result.output
    assert "/recall" in result.output
    assert "/memories" in result.output
    assert "/forget" in result.output
    assert "/skills" in result.output


import time
from unittest.mock import MagicMock

from picoclaw.scheduling.heartbeat import HeartbeatService
from picoclaw.scheduling.cron import CronJob


def test_cmd_heartbeat_shows_status():
    heartbeat = MagicMock(spec=HeartbeatService)
    heartbeat.status.return_value = {
        "running": False,
        "last_run_at": 0,
        "interval": 60,
        "active_hours": (8, 22),
    }
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
    )
    result = handler.parse("/heartbeat")
    assert result.handled
    assert "60" in result.output


def test_cmd_trigger_forces_heartbeat():
    heartbeat = MagicMock(spec=HeartbeatService)
    heartbeat.trigger.return_value = "Heartbeat triggered."
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
    )
    result = handler.parse("/trigger")
    assert result.handled
    heartbeat.trigger.assert_called_once()


def test_cmd_cron_lists_jobs():
    cron = MagicMock()
    cron.get_jobs.return_value = [
        CronJob(id="j1", name="Job1", enabled=True, schedule_kind="every",
                schedule_config={"every_seconds": 60}, payload={}, next_run=time.time() + 30),
    ]
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        cron_service=cron,
    )
    result = handler.parse("/cron")
    assert result.handled
    assert "j1" in result.output


def test_cmd_cron_enable():
    cron = MagicMock()
    cron.enable_job.return_value = True
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        cron_service=cron,
    )
    result = handler.parse("/cron enable my-job")
    assert result.handled
    cron.enable_job.assert_called_with("my-job")


def test_cmd_lanes():
    from picoclaw.concurrency import CommandQueue

    heartbeat = MagicMock()
    heartbeat.running = False
    cq = CommandQueue()
    cq.get_or_create_lane("main")
    handler = CommandHandler(
        store=MagicMock(),
        guard=MagicMock(),
        messages=[],
        heartbeat_service=heartbeat,
        command_queue=cq,
    )
    result = handler.parse("/lanes")
    assert result.handled
    assert "main" in result.output
    assert "active=" in result.output
