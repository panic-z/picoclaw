# tests/test_commands_concurrency.py
import pytest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from picoclaw.sessions import SessionStore, CommandHandler
from picoclaw.sessions.tokens import TokenCounter
from picoclaw.sessions.guard import ContextGuard
from picoclaw.concurrency import CommandQueue


@pytest.fixture
def handler():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("openai", "gpt-4o")
        guard = ContextGuard(counter, MagicMock())
        cq = CommandQueue()
        cq.get_or_create_lane("main")
        cq.get_or_create_lane("cron")

        handler = CommandHandler(
            store,
            guard,
            [],
            command_queue=cq,
        )
        yield handler


def test_cmd_lanes(handler):
    result = handler.parse("/lanes")
    assert "main" in result.output
    assert "active=" in result.output


def test_cmd_queue(handler):
    result = handler.parse("/queue main")
    assert "queued=" in result.output


def test_cmd_generation(handler):
    result = handler.parse("/generation")
    assert "Generation counters" in result.output


def test_cmd_reset(handler):
    result = handler.parse("/reset")
    assert "incremented" in result.output


def test_cmd_concurrency(handler):
    result = handler.parse("/concurrency main 3")
    assert "main" in result.output
    assert "3" in result.output


def test_cmd_lanes_no_queue():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("openai", "gpt-4o")
        guard = ContextGuard(counter, MagicMock())
        handler = CommandHandler(store, guard, [])
        result = handler.parse("/lanes")
        assert "not available" in result.output


def test_cmd_queue_no_lane_name(handler):
    result = handler.parse("/queue")
    assert "Usage" in result.output


def test_cmd_concurrency_invalid_max(handler):
    result = handler.parse("/concurrency main abc")
    assert "integer" in result.output


def test_cmd_concurrency_missing_args(handler):
    result = handler.parse("/concurrency main")
    assert "Usage" in result.output
