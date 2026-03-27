import pytest
from picoclaw.resilience import FailoverReason, classify_failure

def test_classify_rate_limit():
    exc = Exception("Rate limit exceeded (429)")
    assert classify_failure(exc) == FailoverReason.rate_limit

def test_classify_auth():
    exc = Exception("Invalid API key (401)")
    assert classify_failure(exc) == FailoverReason.auth

def test_classify_timeout():
    exc = Exception("Request timed out")
    assert classify_failure(exc) == FailoverReason.timeout

def test_classify_overflow():
    exc = Exception("Context length exceeded")
    assert classify_failure(exc) == FailoverReason.overflow

def test_classify_unknown():
    exc = Exception("Something weird happened")
    assert classify_failure(exc) == FailoverReason.unknown
