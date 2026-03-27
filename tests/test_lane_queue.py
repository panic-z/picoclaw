# tests/test_lane_queue.py
import pytest
import time
from concurrent.futures import Future
from picoclaw.concurrency import LaneQueue

def test_enqueue_returns_future():
    lane = LaneQueue("test")
    future = lane.enqueue(lambda: "result")
    assert isinstance(future, Future)

def test_future_receives_result():
    lane = LaneQueue("test")
    future = lane.enqueue(lambda: "hello")
    assert future.result(timeout=2) == "hello"

def test_future_receives_exception():
    lane = LaneQueue("test")
    def raise_error():
        raise ValueError("test error")
    future = lane.enqueue(raise_error)
    with pytest.raises(ValueError, match="test error"):
        future.result(timeout=2)

def test_max_concurrency_respected():
    lane = LaneQueue("test", max_concurrency=2)
    started = []
    
    def slow_task(n):
        started.append(n)
        time.sleep(0.1)
        return n
    
    futures = [lane.enqueue(lambda n=i: slow_task(n)) for i in range(4)]
    time.sleep(0.05)
    
    assert len(started) <= 2
    results = [f.result(timeout=2) for f in futures]
    assert sorted(results) == [0, 1, 2, 3]

def test_generation_skips_stale_pump():
    lane = LaneQueue("test")
    future1 = lane.enqueue(lambda: "first")
    future1.result(timeout=2)
    
    with lane._condition:
        lane._generation += 1
    
    future2 = lane.enqueue(lambda: "second", generation=0)
    result = future2.result(timeout=2)
    assert result == "second"

def test_stats_accurate():
    lane = LaneQueue("mytest", max_concurrency=1)
    stats = lane.stats()
    assert stats["name"] == "mytest"
    assert stats["active"] == 0
    assert stats["queued"] == 0
    assert stats["max"] == 1
    assert stats["generation"] == 0
