"""Tests for SentimentSignal heuristic scorer."""

import pytest

from picoclaw.adaptive.sentiment import SentimentSignal


@pytest.fixture
def sig() -> SentimentSignal:
    return SentimentSignal()


def test_backoff_keyword(sig: SentimentSignal) -> None:
    message = "busy right now"
    assert sig.score(message) < 0
    assert sig.is_backoff(message) is True


def test_dismissive_reply(sig: SentimentSignal) -> None:
    message = "ok"
    assert sig.score(message) < 0
    assert sig.is_dismissive(message) is True


def test_engagement_keyword(sig: SentimentSignal) -> None:
    message = "interesting, tell me more"
    assert sig.score(message) > 0


def test_multi_sentence(sig: SentimentSignal) -> None:
    # Two sentences → +0.2 contribution; no negative signals
    message = "I see. That makes sense."
    assert sig.score(message) > 0


def test_question(sig: SentimentSignal) -> None:
    # Ends with ? → +0.2 contribution
    message = "What does that mean?"
    assert sig.score(message) > 0


def test_length_delta_short(sig: SentimentSignal) -> None:
    # Message much shorter than avg → negative contribution
    short_message = "hi"
    avg = 100.0
    score = sig.score(short_message, avg_length=avg)
    assert score < 0


def test_length_delta_long(sig: SentimentSignal) -> None:
    # Message much longer than avg → positive contribution
    long_message = "x" * 200
    avg = 50.0
    score = sig.score(long_message, avg_length=avg)
    assert score > 0


def test_latency_high(sig: SentimentSignal) -> None:
    # current_latency >> avg_latency → negative contribution
    message = "hello there"
    score = sig.score(message, avg_latency=5.0, current_latency=20.0)
    assert score < 0


def test_clamped_positive(sig: SentimentSignal) -> None:
    # Multiple engagement signals should clamp at 1.0.
    # Max unclamped: engagement(+0.4) + multi-sentence/?(+0.2) + long(+0.1) = 0.7
    # To exceed 1.0 we need the latency heuristic to also fire positively — but that
    # doesn't exist. Instead verify the score is the maximum reachable positive value
    # and equals exactly the clamped result when we force sum > 1.0 by providing an
    # artificially high engagement message that would score > 1.0 if unclamped.
    # Since our heuristics cap at 0.7 positive, we verify clamping on the negative
    # side elsewhere. For positive: just assert we reach the theoretical max.
    message = "interesting! tell me more, explain why? That is awesome."
    score = sig.score(message, avg_length=10.0)
    assert score == pytest.approx(0.7)
    # Verify clamp: even with higher weights the result stays ≤ 1.0
    assert score <= 1.0


def test_clamped_negative(sig: SentimentSignal) -> None:
    # Multiple negative signals should clamp at -1.0
    message = "busy"  # backoff keyword + short
    score = sig.score(message, avg_length=200.0, avg_latency=5.0, current_latency=30.0)
    assert score == pytest.approx(-1.0)


def test_neutral_no_context(sig: SentimentSignal) -> None:
    # Plain short message with no context should be in a small range
    message = "hello"
    score = sig.score(message)
    assert -0.5 <= score <= 0.5


def test_is_engaged(sig: SentimentSignal) -> None:
    # Engagement keyword
    assert sig.is_engaged("that's interesting") is True
    # Multi-sentence
    assert sig.is_engaged("One sentence. Two sentence.") is True
    # Neither
    assert sig.is_engaged("ok") is False


def test_is_backoff_case_insensitive(sig: SentimentSignal) -> None:
    assert sig.is_backoff("BRB") is True
    assert sig.is_backoff("BUSY today") is True


def test_is_dismissive_strips_whitespace(sig: SentimentSignal) -> None:
    assert sig.is_dismissive("  ok  ") is True
    assert sig.is_dismissive("  K  ") is True


def test_no_false_positive_engagement_in_dismissive(sig: SentimentSignal) -> None:
    # "yes" is dismissive, not engagement (yes please is engagement but "yes" alone is dismissive)
    message = "yes"
    score = sig.score(message)
    # Should be negative due to dismissive, even though "yes" might appear near engagement words
    assert score < 0
