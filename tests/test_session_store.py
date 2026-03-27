import tempfile
from pathlib import Path
from picoclaw.sessions.store import SessionStore


def test_create_and_get_session():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("test-project")

        assert session_id is not None
        assert store.get_current_session() == session_id


def test_load_empty_session():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("test")

        messages = store.load_session(session_id)
        assert messages == []


def test_save_and_load_messages():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("test")
        store.load_session(session_id)

        from picoclaw.core.message import Message

        messages = [
            Message(role="user", content="Hello"),
            Message(role="assistant", content="Hi there!"),
        ]
        store.save_turn(messages)

        # Reload
        loaded = store.load_session(session_id)
        assert len(loaded) == 2
        assert loaded[0].role == "user"
        assert loaded[0].content == "Hello"


def test_list_sessions():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("project-a")
        store.create_session("project-b")

        sessions = store.list_sessions()
        names = [s.name for s in sessions]
        assert "project-a" in names
        assert "project-b" in names


def test_switch_session():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        id1 = store.create_session("first")
        id2 = store.create_session("second")

        # Switch back to first by prefix
        store.switch_session("fir")
        assert store.get_current_session() == id1


def test_delete_session():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("to-delete")
        store.create_session("keep")

        store.delete_session("to-delete")
        sessions = store.list_sessions()
        names = [s.name for s in sessions]
        assert "to-delete" not in names


def test_rename_session():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        store.create_session("old-name")
        store.rename_session("new-name")

        sessions = store.list_sessions()
        names = [s.name for s in sessions]
        assert "new-name" in names
        assert "old-name" not in names


def test_export_session_markdown():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(Path(tmpdir))
        session_id = store.create_session("export-test")
        store.load_session(session_id)

        from picoclaw.core.message import Message

        messages = [Message(role="user", content="Hello")]
        store.save_turn(messages)

        export = store.export_session(format="markdown")
        assert "Hello" in export


def test_get_or_create_session_creates_new(tmp_path):
    store = SessionStore(tmp_path)
    session_id = store.get_or_create_session("feishu:app1:chat123")

    assert session_id is not None
    assert store._index["sessions"][session_id]["name"] == "feishu:app1:chat123"


def test_get_or_create_session_returns_existing(tmp_path):
    store = SessionStore(tmp_path)
    first_id = store.get_or_create_session("cli:local:user1")
    second_id = store.get_or_create_session("cli:local:user1")

    assert first_id == second_id
