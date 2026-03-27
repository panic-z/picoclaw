import time
import pytest
from picoclaw.resilience import AuthProfile, ProfileManager, FailoverReason


def test_select_profile_returns_available():
    profiles = [AuthProfile(api_key="key1", provider="openai")]
    mgr = ProfileManager(profiles)
    assert mgr.select_profile("openai") is not None


def test_select_profile_skips_cooldown():
    profile = AuthProfile(api_key="key1", provider="openai", cooldown_until=time.time() + 100)
    mgr = ProfileManager([profile])
    assert mgr.select_profile("openai") is None


def test_mark_failure_sets_cooldown():
    profile = AuthProfile(api_key="key1", provider="openai")
    mgr = ProfileManager([profile])
    mgr.mark_failure(profile, FailoverReason.rate_limit, 60.0)
    assert profile.cooldown_until > time.time()
    assert profile.failure_reason == "rate_limit"


def test_mark_success_clears_failure():
    profile = AuthProfile(api_key="key1", provider="openai", failure_reason="rate_limit")
    mgr = ProfileManager([profile])
    mgr.mark_success(profile)
    assert profile.failure_reason is None
    assert profile.last_good_at > 0
