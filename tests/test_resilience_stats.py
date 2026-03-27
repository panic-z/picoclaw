import pytest
from picoclaw.resilience import ResilienceStats, SimulatedFailure, FailoverReason

def test_stats_record_failure():
    stats = ResilienceStats()
    stats.record_failure(FailoverReason.rate_limit)
    stats.record_failure(FailoverReason.rate_limit)
    assert stats.failures_by_reason["rate_limit"] == 2

def test_simulated_failure_arms_and_raises():
    SimulatedFailure.arm(FailoverReason.timeout)
    with pytest.raises(Exception) as exc_info:
        SimulatedFailure.check_and_raise()
    assert "timeout" in str(exc_info.value).lower()

def test_simulated_failure_clears_after_raise():
    SimulatedFailure.arm(FailoverReason.auth)
    try:
        SimulatedFailure.check_and_raise()
    except:
        pass
    SimulatedFailure.check_and_raise()  # should not raise
