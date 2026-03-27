# tests/test_session_errors.py
from picoclaw.sessions.errors import (
    SessionError,
    SessionNotFoundError,
    ContextOverflowError,
    CompactionError,
)


def test_session_error_hierarchy():
    assert issubclass(SessionNotFoundError, SessionError)
    assert issubclass(ContextOverflowError, SessionError)
    assert issubclass(CompactionError, SessionError)


def test_error_messages():
    err = SessionNotFoundError("test-session")
    assert "test-session" in str(err)
