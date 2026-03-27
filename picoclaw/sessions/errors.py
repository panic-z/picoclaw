class SessionError(Exception):
    """Base class for session errors."""


class SessionNotFoundError(SessionError):
    """Session does not exist."""

    def __init__(self, name_or_id: str):
        super().__init__(f"Session not found: {name_or_id}")


class ContextOverflowError(SessionError):
    """Context window exceeded after all recovery attempts."""


class CompactionError(SessionError):
    """Failed to compact history."""
