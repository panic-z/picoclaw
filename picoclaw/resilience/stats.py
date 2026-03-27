import threading
from dataclasses import dataclass, field
from .classifier import FailoverReason


@dataclass
class ResilienceStats:
    total_attempts: int = 0
    total_successes: int = 0
    failures_by_reason: dict[str, int] = field(default_factory=dict)
    fallback_uses: int = 0
    compactions: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_failure(self, reason: FailoverReason) -> None:
        with self._lock:
            self.failures_by_reason[reason.value] = self.failures_by_reason.get(reason.value, 0) + 1

    def summary(self) -> str:
        with self._lock:
            return f"""Resilience stats:
  Attempts: {self.total_attempts}
  Successes: {self.total_successes}
  Failures: {dict(self.failures_by_reason)}
  Fallback uses: {self.fallback_uses}
  Compactions: {self.compactions}"""

    def increment_attempts(self) -> None:
        with self._lock:
            self.total_attempts += 1

    def increment_successes(self) -> None:
        with self._lock:
            self.total_successes += 1

    def increment_fallback_uses(self) -> None:
        with self._lock:
            self.fallback_uses += 1

    def increment_compactions(self) -> None:
        with self._lock:
            self.compactions += 1


class SimulatedError(Exception):
    pass


class SimulatedFailure:
    _armed: FailoverReason | None = None
    _lock = threading.Lock()

    @classmethod
    def arm(cls, reason: FailoverReason) -> None:
        with cls._lock:
            cls._armed = reason

    @classmethod
    def check_and_raise(cls) -> None:
        with cls._lock:
            if cls._armed:
                reason = cls._armed
                cls._armed = None
                raise SimulatedError(f"Simulated {reason.value} failure")
