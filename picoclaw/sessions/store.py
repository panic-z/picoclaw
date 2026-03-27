import json
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from picoclaw.core.message import Message, ToolCall
from picoclaw.sessions.errors import SessionNotFoundError

log = logging.getLogger(__name__)


@dataclass
class SessionInfo:
    id: str
    name: str
    created_at: float
    updated_at: float
    message_count: int


class SessionStore:
    """Manages session persistence with JSONL storage."""

    def __init__(self, sessions_dir: Path):
        self._sessions_dir = sessions_dir
        self._sessions_dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self._sessions_dir / "index.json"
        self._lock = threading.Lock()
        self._index = self._load_index()
        self._current_session_id: str | None = None
        self._current_path: Path | None = None
        self._history: list[Message] = []
        self._persisted_count: int = 0

    def _load_index(self) -> dict[str, Any]:
        if self._index_path.exists():
            try:
                return json.loads(self._index_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                log.warning("index.json corrupted or missing, starting fresh")
        return {"current": None, "sessions": {}}

    def _save_index(self) -> None:
        self._index_path.write_text(json.dumps(self._index, indent=2))

    def create_session(self, name: str) -> str:
        session_id = str(uuid.uuid4())[:16]
        timestamp = datetime.now(timezone.utc).isoformat()

        session_path = self._sessions_dir / f"{session_id}.jsonl"
        session_path.touch()

        with self._lock:
            self._index["sessions"][session_id] = {
                "name": name,
                "created": timestamp,
                "updated": timestamp,
            }
            self._index["current"] = session_id
            self._save_index()

            self._current_session_id = session_id
            self._current_path = session_path
            self._history = []
            self._persisted_count = 0

        return session_id

    def get_current_session(self) -> str | None:
        with self._lock:
            return self._current_session_id or self._index.get("current")

    def get_or_create_session(self, session_key: str) -> str:
        """Get existing session by key or create new one.

        Used for peer-scoped sessions where session_key is like:
        'feishu:app_id:chat_id' or 'cli:cli-local:cli-user'
        """
        with self._lock:
            for sid, info in self._index["sessions"].items():
                if info["name"] == session_key:
                    return sid

            session_id = str(uuid.uuid4())[:16]
            timestamp = datetime.now(timezone.utc).isoformat()

            session_path = self._sessions_dir / f"{session_id}.jsonl"
            session_path.touch()

            self._index["sessions"][session_id] = {
                "name": session_key,
                "created": timestamp,
                "updated": timestamp,
            }
            self._index["current"] = session_id
            self._save_index()

            self._current_session_id = session_id
            self._current_path = session_path
            self._history = []
            self._persisted_count = 0

            return session_id

    def load_session(self, session_id: str) -> list[Message]:
        with self._lock:
            if session_id not in self._index["sessions"]:
                raise SessionNotFoundError(session_id)

            session_path = self._sessions_dir / f"{session_id}.jsonl"
            if not session_path.exists():
                raise SessionNotFoundError(session_id)

            self._current_session_id = session_id
            self._current_path = session_path
            self._history = self._rebuild_history(session_path)
            self._persisted_count = len(self._history)

            self._index["current"] = session_id
            self._save_index()

            return list(self._history)

    def save_turn(self, messages: list[Message]) -> None:
        with self._lock:
            if not self._current_path:
                raise RuntimeError("No session loaded")

            new_messages = messages[self._persisted_count :]
            if not new_messages:
                return

            with self._current_path.open("a") as f:
                for msg in new_messages:
                    record = self._message_to_record(msg)
                    f.write(json.dumps(record) + "\n")

            self._history = list(messages)
            self._persisted_count = len(messages)

            if self._current_session_id:
                self._index["sessions"][self._current_session_id]["updated"] = (
                    datetime.now(timezone.utc).isoformat()
                )
                self._save_index()

    def _rebuild_history(self, path: Path) -> list[Message]:
        messages: list[Message] = []
        if not path.exists():
            return messages

        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                log.warning("Skipping corrupted line in session %s: %.80r", path.stem, line)
                continue
            msg = self._record_to_message(record)
            if msg:
                messages.append(msg)

        return messages

    def _message_to_record(self, msg: Message) -> dict[str, Any]:
        if msg.role == "tool":
            return {
                "type": "tool_result",
                "tool_call_id": msg.tool_call_id,
                "content": msg.content,
            }

        record: dict[str, Any] = {
            "type": msg.role,
            "content": msg.content,
        }

        if msg.tool_calls:
            record["tool_calls"] = [
                {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                for tc in msg.tool_calls
            ]

        return record

    def _record_to_message(self, record: dict[str, Any]) -> Message | None:
        record_type = record.get("type")

        if record_type == "tool_result":
            return Message(
                role="tool",
                content=record.get("content"),
                tool_call_id=record.get("tool_call_id"),
            )

        if record_type == "compaction":
            return Message(role="system", content=record.get("summary"))

        if record_type in ("user", "assistant", "system"):
            tool_calls = None
            if "tool_calls" in record:
                tool_calls = [
                    ToolCall(
                        id=tc["id"],
                        name=tc["name"],
                        arguments=tc["arguments"],
                    )
                    for tc in record["tool_calls"]
                ]

            return Message(
                role=record_type,  # type: ignore[arg-type]
                content=record.get("content"),
                tool_calls=tool_calls,
            )

        return None

    def list_sessions(self) -> list[SessionInfo]:
        """Returns all sessions sorted by updated time (most recent first)."""
        with self._lock:
            sessions_data = dict(self._index["sessions"])
        
        sessions = []
        for session_id, data in sessions_data.items():
            session_path = self._sessions_dir / f"{session_id}.jsonl"
            message_count = 0
            if session_path.exists():
                message_count = sum(
                    1 for line in session_path.read_text().splitlines() if line.strip()
                )

            created_at = datetime.fromisoformat(data["created"]).timestamp()
            updated_at = datetime.fromisoformat(data["updated"]).timestamp()

            sessions.append(
                SessionInfo(
                    id=session_id,
                    name=data["name"],
                    created_at=created_at,
                    updated_at=updated_at,
                    message_count=message_count,
                )
            )

        sessions.sort(key=lambda s: s.updated_at, reverse=True)
        return sessions

    def _resolve_session(self, name_or_id: str) -> str:
        """Find session by exact ID, exact name, or name prefix."""
        with self._lock:
            if name_or_id in self._index["sessions"]:
                return name_or_id

            for session_id, data in self._index["sessions"].items():
                if data["name"] == name_or_id:
                    return session_id

            matches = []
            for session_id, data in self._index["sessions"].items():
                if data["name"].startswith(name_or_id):
                    matches.append(session_id)

        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous session prefix: {name_or_id}")

        raise SessionNotFoundError(name_or_id)

    def switch_session(self, name_or_id: str) -> str:
        """Switch to a session by name, ID, or name prefix."""
        session_id = self._resolve_session(name_or_id)
        self.load_session(session_id)
        return session_id

    def delete_session(self, name_or_id: str) -> None:
        """Delete a session and its JSONL file."""
        session_id = self._resolve_session(name_or_id)

        session_path = self._sessions_dir / f"{session_id}.jsonl"
        if session_path.exists():
            session_path.unlink()

        with self._lock:
            del self._index["sessions"][session_id]

            if self._index["current"] == session_id:
                self._index["current"] = None
                self._current_session_id = None
                self._current_path = None
                self._history = []
                self._persisted_count = 0

            self._save_index()

    def rename_session(self, new_name: str, name_or_id: str | None = None) -> None:
        """Rename a session. If name_or_id is None, renames current session."""
        with self._lock:
            if name_or_id is None:
                session_id = self._current_session_id
                if session_id is None:
                    raise RuntimeError("No session loaded")
            else:
                session_id = self._resolve_session(name_or_id)

            self._index["sessions"][session_id]["name"] = new_name
            self._save_index()

    def export_session(
        self, name_or_id: str | None = None, format: str = "markdown"
    ) -> str:
        """Export session to markdown or json format."""
        with self._lock:
            if name_or_id is None:
                session_id = self._current_session_id
                if session_id is None:
                    raise RuntimeError("No session loaded")
            else:
                session_id = self._resolve_session(name_or_id)
            session_data = dict(self._index["sessions"][session_id])

        session_path = self._sessions_dir / f"{session_id}.jsonl"
        messages = self._rebuild_history(session_path)

        if format == "json":
            return json.dumps(
                {
                    "id": session_id,
                    "name": session_data["name"],
                    "created": session_data["created"],
                    "updated": session_data["updated"],
                    "messages": [self._message_to_record(m) for m in messages],
                },
                indent=2,
            )

        lines = [
            f"# Session: {session_data['name']}",
            f"ID: {session_id}",
            f"Created: {session_data['created']}",
            "",
        ]

        for msg in messages:
            role_label = msg.role.upper()
            lines.append(f"## {role_label}")
            if msg.content:
                lines.append(msg.content)
            if msg.tool_calls:
                for tc in msg.tool_calls:
                    lines.append(f"\n**Tool Call:** {tc.name}")
                    lines.append(f"```json\n{tc.arguments}\n```")
            lines.append("")

        return "\n".join(lines)
