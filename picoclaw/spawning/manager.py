import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from threading import Timer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.spawning.announce import Announcer


@dataclass
class SpawnRecord:
    run_id: str
    parent_session_key: str
    child_session_key: str
    agent_id: str
    task: str
    status: str  # pending | running | completed | failed | timed_out
    depth: int
    created_at: datetime
    timeout_seconds: int | None = None
    result: str | None = None
    _cancelled: bool = field(default=False, repr=False)
    _announced: bool = field(default=False, repr=False)
    _timer: Timer | None = field(default=None, repr=False)


class SpawnManager:
    CLEANUP_AGE = timedelta(minutes=60)

    def __init__(self, max_per_parent: int, max_global: int, max_depth: int):
        self._max_per_parent = max_per_parent
        self._max_global = max_global
        self._max_depth = max_depth
        self._lock = threading.Lock()
        self._records: dict[str, SpawnRecord] = {}
        self._announcer: "Announcer | None" = None

    def set_announcer(self, announcer: "Announcer") -> None:
        self._announcer = announcer

    def current_depth(self, session_key: str) -> int:
        return session_key.count(":subagent:")

    def spawn(
        self,
        parent_session_key: str,
        agent_id: str,
        task: str,
        timeout_seconds: int | None = 300,
    ) -> SpawnRecord:
        with self._lock:
            self._cleanup_stale()

            depth = self.current_depth(parent_session_key) + 1
            if depth > self._max_depth:
                raise ValueError(
                    f"Max spawn depth exceeded ({depth} > {self._max_depth})"
                )

            active_for_parent = sum(
                1 for r in self._records.values()
                if r.parent_session_key == parent_session_key
                and r.status in ("pending", "running")
            )
            if active_for_parent >= self._max_per_parent:
                raise ValueError(
                    f"Max per-parent spawn limit reached "
                    f"({active_for_parent}/{self._max_per_parent})"
                )

            active_global = sum(
                1 for r in self._records.values()
                if r.status in ("pending", "running")
            )
            if active_global >= self._max_global:
                raise ValueError(
                    f"Max global spawn limit reached "
                    f"({active_global}/{self._max_global})"
                )

            run_id = uuid.uuid4().hex[:16]
            child_session_key = f"{parent_session_key}:subagent:{run_id}"

            record = SpawnRecord(
                run_id=run_id,
                parent_session_key=parent_session_key,
                child_session_key=child_session_key,
                agent_id=agent_id,
                task=task,
                status="pending",
                depth=depth,
                created_at=datetime.now(timezone.utc),
                timeout_seconds=timeout_seconds,
            )

            if timeout_seconds and timeout_seconds > 0:
                timer = Timer(timeout_seconds, self._on_timeout, args=[run_id])
                timer.daemon = True
                record._timer = timer
                timer.start()

            self._records[run_id] = record
            return record

    def is_cancelled(self, run_id: str) -> bool:
        """Return True if the spawn was timed out or otherwise cancelled."""
        with self._lock:
            record = self._records.get(run_id)
            return bool(record and record._cancelled)

    def get_active(self, parent_session_key: str) -> list[SpawnRecord]:
        with self._lock:
            return [
                r for r in self._records.values()
                if r.parent_session_key == parent_session_key
                and r.status in ("pending", "running")
            ]

    def on_complete(self, run_id: str, result: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record._cancelled or record._announced:
                return
            if record._timer:
                record._timer.cancel()
            record.status = "completed"
            record.result = result
            record._announced = True

        if self._announcer:
            self._announcer.announce(record)

    def on_failed(self, run_id: str, error: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record._cancelled or record._announced:
                return
            if record._timer:
                record._timer.cancel()
            record.status = "failed"
            record.result = error
            record._announced = True

        if self._announcer:
            self._announcer.announce(record)

    def _on_timeout(self, run_id: str) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if not record:
                return
            if record.status in ("completed", "failed") or record._announced:
                return
            record._cancelled = True
            record._announced = True
            record.status = "timed_out"
            record.result = record.result or "Task timed out"

        if self._announcer:
            self._announcer.announce(record)

    def _cleanup_stale(self) -> None:
        """Remove records that finished more than CLEANUP_AGE ago. Must hold lock."""
        now = datetime.now(timezone.utc)
        to_remove = []
        for rid, r in self._records.items():
            if r.status not in ("completed", "failed", "timed_out"):
                continue
            try:
                age = now - r.created_at
            except TypeError:
                # naive datetime (e.g. set in tests) — treat as very old
                age = self.CLEANUP_AGE + timedelta(seconds=1)
            if age > self.CLEANUP_AGE:
                to_remove.append(rid)
        for rid in to_remove:
            del self._records[rid]
