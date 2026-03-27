from unittest.mock import Mock
from picoclaw.sessions.guard import ContextGuard
from picoclaw.sessions.tokens import TokenCounter
from picoclaw.core.message import Message


def test_get_context_usage():
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    provider = Mock()
    guard = ContextGuard(counter, provider)

    messages = [Message(role="user", content="Hello world")]
    usage = guard.get_context_usage(messages)

    assert usage.used_tokens > 0
    assert usage.max_tokens == 200_000


def test_compact_history():
    counter = TokenCounter("unknown", "unknown")
    provider = Mock()

    # Mock the provider.chat to return a summary
    provider.chat.return_value = Message(role="assistant", content="Summary of conversation")

    guard = ContextGuard(counter, provider)

    messages = [
        Message(role="system", content="You are helpful"),
        Message(role="user", content="Message 1"),
        Message(role="assistant", content="Response 1"),
        Message(role="user", content="Message 2"),
        Message(role="assistant", content="Response 2"),
        Message(role="user", content="Message 3"),
        Message(role="assistant", content="Response 3"),
        Message(role="user", content="Recent message"),
        Message(role="assistant", content="Recent response"),
    ]

    compacted = guard.compact_history(messages)

    # Should have system message with summary + recent messages
    assert compacted[0].role == "system"
    assert "[Previous conversation summary]" in compacted[0].content
    assert len(compacted) < len(messages)
