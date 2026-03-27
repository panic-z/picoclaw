import tempfile
from pathlib import Path
from unittest.mock import Mock

from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard, CommandHandler
from picoclaw.core.message import Message


def test_full_session_flow():
    """Test complete session lifecycle."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        provider = Mock()
        guard = ContextGuard(counter, provider)

        # Create session
        session_id = store.create_session("test-project")
        messages = store.load_session(session_id)

        handler = CommandHandler(store, guard, messages)

        # Add messages
        messages.append(Message(role="user", content="Hello"))
        messages.append(Message(role="assistant", content="Hi there!"))
        store.save_turn(messages)

        # Verify persistence
        loaded = store.load_session(session_id)
        assert len(loaded) == 2

        # Test /context
        result = handler.parse("/context")
        assert "tokens" in result.output.lower()

        # Test /export
        result = handler.parse("/export")
        assert "Hello" in result.output

        # Test /list
        result = handler.parse("/list")
        assert "test-project" in result.output


def test_session_switch_preserves_history():
    """Test switching between sessions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        provider = Mock()
        guard = ContextGuard(counter, provider)

        # Create first session
        id1 = store.create_session("session-1")
        messages = store.load_session(id1)
        messages.append(Message(role="user", content="In session 1"))
        store.save_turn(messages)

        # Create second session
        id2 = store.create_session("session-2")
        messages = store.load_session(id2)
        messages.append(Message(role="user", content="In session 2"))
        store.save_turn(messages)

        # Switch back to first
        store.switch_session("session-1")
        loaded = store.load_session(id1)
        assert loaded[0].content == "In session 1"


def test_context_overflow_recovery():
    """Test that overflow triggers truncation via ResilienceRunner."""
    from picoclaw.resilience import ResilienceRunner, ProfileManager, AuthProfile
    from unittest.mock import MagicMock

    profiles = [AuthProfile(api_key="test-key", provider="openai")]
    mgr = ProfileManager(profiles)

    def factory(api_key, model):
        provider = MagicMock()
        provider.chat.return_value = Message(role="assistant", content="Hello")
        return provider

    runner = ResilienceRunner(mgr, factory, "gpt-4o", [], max_iterations=5)

    messages = [
        Message(role="tool", content="x" * 10000, tool_call_id="test"),
    ]

    truncated = runner._truncate_tool_results(messages)
    assert len(truncated[0].content) < 10000
    assert "[truncated]" in truncated[0].content


def test_command_handler_with_session_operations():
    """Test command handler integration with session store."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        counter = TokenCounter("unknown", "unknown")
        provider = Mock()
        guard = ContextGuard(counter, provider)

        # Create initial session
        session_id = store.create_session("initial")
        messages = store.load_session(session_id)
        handler = CommandHandler(store, guard, messages)

        # Test /new command
        result = handler.parse("/new second-session")
        assert result.handled
        assert "second-session" in result.output

        # Test /list shows both sessions
        result = handler.parse("/list")
        assert "initial" in result.output
        assert "second-session" in result.output

        # Test /rename
        result = handler.parse("/rename renamed-session")
        assert result.handled
        assert "renamed-session" in result.output

        # Test /help
        result = handler.parse("/help")
        assert result.handled
        assert "/new" in result.output
        assert "/switch" in result.output


def test_session_persistence_across_store_instances():
    """Test that sessions persist across store instances."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir)

        # First store instance
        store1 = SessionStore(path)
        session_id = store1.create_session("persistent")
        messages = store1.load_session(session_id)
        messages.append(Message(role="user", content="Persisted message"))
        store1.save_turn(messages)

        # Second store instance (simulates restart)
        store2 = SessionStore(path)
        sessions = store2.list_sessions()
        assert len(sessions) == 1
        assert sessions[0].name == "persistent"

        # Load and verify content
        loaded = store2.load_session(session_id)
        assert len(loaded) == 1
        assert loaded[0].content == "Persisted message"


def test_multiple_turns_in_session():
    """Test multiple conversation turns in a single session."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("multi-turn")
        messages = store.load_session(session_id)

        # First turn
        messages.append(Message(role="user", content="First question"))
        messages.append(Message(role="assistant", content="First answer"))
        store.save_turn(messages)

        # Second turn
        messages.append(Message(role="user", content="Second question"))
        messages.append(Message(role="assistant", content="Second answer"))
        store.save_turn(messages)

        # Third turn
        messages.append(Message(role="user", content="Third question"))
        messages.append(Message(role="assistant", content="Third answer"))
        store.save_turn(messages)

        # Verify all messages persisted
        loaded = store.load_session(session_id)
        assert len(loaded) == 6
        assert loaded[0].content == "First question"
        assert loaded[5].content == "Third answer"


def test_delete_and_recreate_session():
    """Test deleting a session and creating a new one with same name."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))

        # Create and populate session
        id1 = store.create_session("recyclable")
        messages = store.load_session(id1)
        messages.append(Message(role="user", content="Old content"))
        store.save_turn(messages)

        # Delete session
        store.delete_session("recyclable")
        sessions = store.list_sessions()
        assert len(sessions) == 0

        # Create new session with same name
        id2 = store.create_session("recyclable")
        messages = store.load_session(id2)
        assert len(messages) == 0
        assert id1 != id2
