# picoclaw/concurrency/queue.py
import threading
from concurrent.futures import Future
from typing import Callable

from .lane import LaneQueue

LANE_MAIN = "main"
LANE_CRON = "cron"
LANE_HEARTBEAT = "heartbeat"
LANE_SUBAGENT = "subagent"
LANE_ANNOUNCE = "announce"
LANE_MEMORY = "memory"
LANE_WEBHOOK = "webhook"

class CommandQueue:
    def __init__(self):
        self._lanes: dict[str, LaneQueue] = {}
        self._lock = threading.Lock()

    def get_or_create_lane(self, name: str, max_concurrency: int = 1) -> LaneQueue:
        with self._lock:
            if name not in self._lanes:
                self._lanes[name] = LaneQueue(name, max_concurrency)
            return self._lanes[name]

    def enqueue(self, lane_name: str, fn: Callable) -> Future:
        lane = self.get_or_create_lane(lane_name)
        return lane.enqueue(fn)

    def set_concurrency(self, lane_name: str, max_concurrency: int) -> None:
        lane = self.get_or_create_lane(lane_name)
        lane.set_max_concurrency(max_concurrency)

    def reset_all(self) -> None:
        with self._lock:
            lanes = list(self._lanes.values())
        for lane in lanes:
            lane.increment_generation()

    def wait_for_idle(self, lane_name: str, timeout: float | None = None) -> bool:
        lane = self.get_or_create_lane(lane_name)
        with lane._condition:
            return lane._condition.wait_for(
                lambda: lane._active_count == 0 and len(lane._deque) == 0,
                timeout=timeout
            )

    def all_stats(self) -> list[dict]:
        with self._lock:
            lanes = list(self._lanes.values())
        return [lane.stats() for lane in lanes]
