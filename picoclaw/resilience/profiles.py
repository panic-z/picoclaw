import threading
import time
from dataclasses import dataclass

from .classifier import FailoverReason


@dataclass
class AuthProfile:
    api_key: str
    provider: str
    cooldown_until: float = 0.0
    failure_reason: str | None = None
    last_good_at: float = 0.0


class ProfileManager:
    def __init__(self, profiles: list[AuthProfile]):
        self.profiles = profiles
        self._lock = threading.Lock()

    def select_profile(self, provider: str) -> AuthProfile | None:
        now = time.time()
        with self._lock:
            for profile in self.profiles:
                if profile.provider == provider and now >= profile.cooldown_until:
                    return profile
        return None

    def mark_failure(self, profile: AuthProfile, reason: FailoverReason, cooldown_seconds: float) -> None:
        with self._lock:
            profile.cooldown_until = time.time() + cooldown_seconds
            profile.failure_reason = reason.value

    def mark_success(self, profile: AuthProfile) -> None:
        with self._lock:
            profile.failure_reason = None
            profile.last_good_at = time.time()

    def get_cooldown_status(self) -> list[dict]:
        now = time.time()
        with self._lock:
            return [
                {
                    "provider": p.provider,
                    "on_cooldown": now < p.cooldown_until,
                    "remaining": max(0, p.cooldown_until - now),
                    "reason": p.failure_reason,
                }
                for p in self.profiles
            ]
