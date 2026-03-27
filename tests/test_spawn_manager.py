import pytest
from unittest.mock import MagicMock
from picoclaw.spawning.manager import SpawnManager


def test_spawn_creates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    record = mgr.spawn(
        parent_session_key="agent:luna:direct:user1",
        agent_id="luna",
        task="research topic X",
    )
    assert record.status == "pending"
    assert record.agent_id == "luna"
    assert record.task == "research topic X"
    assert record.depth == 1
    assert record.child_session_key == f"agent:luna:direct:user1:subagent:{record.run_id}"


def test_spawn_depth_computation():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=3)
    assert mgr.current_depth("agent:luna:direct:user1") == 0
    assert mgr.current_depth("agent:luna:direct:user1:subagent:abc") == 1
    assert mgr.current_depth("agent:luna:direct:user1:subagent:abc:subagent:def") == 2


def test_spawn_rejects_at_max_per_parent():
    mgr = SpawnManager(max_per_parent=2, max_global=8, max_depth=2)
    parent = "agent:luna:direct:user1"
    mgr.spawn(parent, "luna", "task1")
    mgr.spawn(parent, "luna", "task2")
    with pytest.raises(ValueError, match="per-parent"):
        mgr.spawn(parent, "luna", "task3")


def test_spawn_rejects_at_max_global():
    mgr = SpawnManager(max_per_parent=5, max_global=2, max_depth=2)
    mgr.spawn("agent:luna:direct:user1", "luna", "task1")
    mgr.spawn("agent:luna:direct:user2", "luna", "task2")
    with pytest.raises(ValueError, match="global"):
        mgr.spawn("agent:luna:direct:user3", "luna", "task3")


def test_spawn_rejects_at_max_depth():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=1)
    parent = "agent:luna:direct:user1:subagent:abc"
    with pytest.raises(ValueError, match="depth"):
        mgr.spawn(parent, "luna", "task")


def test_on_complete_updates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_complete(record.run_id, "the result")
    assert record.status == "completed"
    assert record.result == "the result"
    announcer.announce.assert_called_once_with(record)


def test_on_complete_noop_if_cancelled():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    record._cancelled = True
    mgr.on_complete(record.run_id, "late result")
    assert record.status != "completed"
    announcer.announce.assert_not_called()


def test_timeout_sets_cancelled_and_announces():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task", timeout_seconds=1)
    # Directly call _on_timeout to test the handler
    mgr._on_timeout(record.run_id)
    assert record.status == "timed_out"
    assert record._cancelled is True
    announcer.announce.assert_called_once_with(record)


def test_timeout_noop_if_already_completed():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task", timeout_seconds=1)
    mgr.on_complete(record.run_id, "done")
    announcer.reset_mock()
    # Timeout fires after completion — should no-op
    mgr._on_timeout(record.run_id)
    assert record.status == "completed"
    announcer.announce.assert_not_called()


def test_on_failed_updates_record():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_failed(record.run_id, "something broke")
    assert record.status == "failed"
    assert record.result == "something broke"
    announcer.announce.assert_called_once_with(record)


def test_get_active_returns_pending_and_running():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    parent = "agent:luna:direct:user1"
    r1 = mgr.spawn(parent, "luna", "task1")
    r2 = mgr.spawn(parent, "luna", "task2")
    mgr.on_complete(r1.run_id, "done")
    active = mgr.get_active(parent)
    assert len(active) == 1
    assert active[0].run_id == r2.run_id


def test_completed_records_free_capacity():
    mgr = SpawnManager(max_per_parent=2, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    parent = "agent:luna:direct:user1"
    r1 = mgr.spawn(parent, "luna", "task1")
    mgr.spawn(parent, "luna", "task2")
    mgr.on_complete(r1.run_id, "done")
    # Should succeed now — one slot freed
    r3 = mgr.spawn(parent, "luna", "task3")
    assert r3.status == "pending"


def test_lazy_cleanup_prunes_old_records():
    mgr = SpawnManager(max_per_parent=5, max_global=8, max_depth=2)
    announcer = MagicMock()
    mgr.set_announcer(announcer)
    record = mgr.spawn("agent:luna:direct:user1", "luna", "task")
    mgr.on_complete(record.run_id, "done")
    # Simulate age > 60 minutes
    record.created_at = record.created_at.__class__(2000, 1, 1)
    # Trigger cleanup via another spawn
    mgr.spawn("agent:luna:direct:user2", "luna", "task2")
    assert record.run_id not in mgr._records
