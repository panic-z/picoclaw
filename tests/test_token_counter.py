from picoclaw.sessions.tokens import TokenCounter
from picoclaw.core.message import Message


def test_heuristic_counting():
    counter = TokenCounter("unknown", "unknown-model")
    count = counter.count_text("Hello world")
    assert count > 0
    assert count == len("Hello world") // 4


def test_context_limit():
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    assert counter.get_context_limit() == 200_000


def test_count_messages():
    counter = TokenCounter("unknown", "unknown")
    messages = [
        Message(role="user", content="Hello"),
        Message(role="assistant", content="Hi there!"),
    ]
    count = counter.count_messages(messages)
    assert count > 0
