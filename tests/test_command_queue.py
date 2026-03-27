# tests/test_command_queue.py
import pytest
import time
from picoclaw.concurrency import CommandQueue, LaneQueue

def test_lazy_lane_creation():
    cq = CommandQueue()
    assert len(cq._lanes) == 0
    lane = cq.get_or_create_lane("test")
    assert isinstance(lane, LaneQueue)
    assert len(cq._lanes) == 1

def test_enqueue_to_named_lane():
    cq = CommandQueue()
    future = cq.enqueue("myqueue", lambda: 42)
    assert future.result(timeout=2) == 42
    assert "myqueue" in cq._lanes

def test_reset_all_increments_generations():
    cq = CommandQueue()
    cq.get_or_create_lane("a")
    cq.get_or_create_lane("b")
    cq.reset_all()
    assert cq._lanes["a"]._generation == 1
    assert cq._lanes["b"]._generation == 1

def test_wait_for_idle_blocks():
    cq = CommandQueue()
    cq.enqueue("test", lambda: "done")
    result = cq.wait_for_idle("test", timeout=2)
    assert result is True

def test_wait_for_idle_timeout_returns_false():
    cq = CommandQueue()
    cq.enqueue("test", lambda: time.sleep(1))
    result = cq.wait_for_idle("test", timeout=0.1)
    assert result is False

def test_set_concurrency_updates_lane():
    cq = CommandQueue()
    cq.get_or_create_lane("test", max_concurrency=1)
    cq.set_concurrency("test", 5)
    assert cq._lanes["test"].max_concurrency == 5
