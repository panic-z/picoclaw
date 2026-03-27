from unittest.mock import MagicMock, call
from datetime import datetime, timezone
from picoclaw.spawning.announce import Announcer
from picoclaw.spawning.manager import SpawnRecord


def _make_record(**overrides) -> SpawnRecord:
    defaults = dict(
        run_id="abc123",
        parent_session_key="agent:luna:direct:user1",
        child_session_key="agent:luna:direct:user1:subagent:abc123",
        agent_id="luna",
        task="research topic X",
        status="completed",
        depth=1,
        created_at=datetime.now(timezone.utc),
        result="The research found Y.",
    )
    defaults.update(overrides)
    return SpawnRecord(**defaults)


def test_announce_calls_gateway_submit():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record()
    announcer.announce(record)
    gateway.submit.assert_called_once()


def test_announce_message_format():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record()
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert msg.sender_id == "system"
    assert msg.channel == "internal"
    assert msg.target_session_key == "agent:luna:direct:user1"
    assert "luna" in msg.text
    assert "research topic X" in msg.text
    assert "The research found Y." in msg.text
    assert "completed" in msg.text


def test_announce_failed_status():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record(status="failed", result="Error: something broke")
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert "failed" in msg.text
    assert "Error: something broke" in msg.text


def test_announce_timed_out_status():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record(status="timed_out", result="Task timed out")
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert "timed_out" in msg.text


def test_announce_none_result():
    gateway = MagicMock()
    announcer = Announcer(gateway)
    record = _make_record(result=None)
    announcer.announce(record)
    msg = gateway.submit.call_args[0][0]
    assert "None" not in msg.text
