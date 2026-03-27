"""Tests for PatternTracker — TDD: write first, implement second."""

from pathlib import Path

import pytest

from picoclaw.adaptive import PatternTracker


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tracker(tmp_path: Path) -> PatternTracker:
    return PatternTracker(base_dir=tmp_path)


def _record(tracker: PatternTracker, *, hour: int, dow: int, channel: str = "cli",
            response_time: float | None = 60.0, length: int = 80,
            sentiment: float = 0.0, n: int = 1) -> None:
    """Record n identical interactions at the given hour/day_of_week."""
    import datetime

    # Build a unix timestamp that falls on the right hour and weekday.
    # Use a fixed reference Monday (2024-01-01 = Monday).
    ref = datetime.datetime(2024, 1, 1 + dow, hour, 0, 0)  # 2024-01-01 is Monday=0
    ts = ref.timestamp()
    for _ in range(n):
        tracker.record_interaction(
            timestamp=ts,
            channel=channel,
            response_time_seconds=response_time,
            message_length=length,
            sentiment_signal=sentiment,
        )


# ---------------------------------------------------------------------------
# 1. record + receptivity
# ---------------------------------------------------------------------------

def test_record_and_receptivity(tmp_path):
    tracker = _make_tracker(tmp_path)
    _record(tracker, hour=9, dow=1, channel="cli", response_time=60.0, n=12)
    score = tracker.get_receptivity(hour=9, day_of_week=1)
    assert 0.0 <= score <= 1.0
    # All interactions had response → response_rate = 1.0, latency moderate
    assert score > 0.5


# ---------------------------------------------------------------------------
# 2. cold start receptivity
# ---------------------------------------------------------------------------

def test_cold_start_receptivity(tmp_path):
    tracker = _make_tracker(tmp_path)
    # No data at all
    assert tracker.get_receptivity(hour=3, day_of_week=6) == 0.5


def test_cold_start_receptivity_few_interactions(tmp_path):
    tracker = _make_tracker(tmp_path)
    # Only 5 interactions (< 10 threshold)
    _record(tracker, hour=9, dow=1, n=5)
    assert tracker.get_receptivity(hour=9, day_of_week=1) == 0.5


# ---------------------------------------------------------------------------
# 3. preferred channel — enough data
# ---------------------------------------------------------------------------

def test_preferred_channel(tmp_path):
    tracker = _make_tracker(tmp_path)
    _record(tracker, hour=14, dow=2, channel="feishu", n=7)
    _record(tracker, hour=14, dow=2, channel="cli", n=2)
    result = tracker.get_preferred_channel(hour=14, day_of_week=2)
    assert result == "feishu"


# ---------------------------------------------------------------------------
# 4. preferred channel cold start (< 5 interactions)
# ---------------------------------------------------------------------------

def test_preferred_channel_cold_start(tmp_path):
    tracker = _make_tracker(tmp_path)
    _record(tracker, hour=14, dow=2, channel="cli", n=4)
    assert tracker.get_preferred_channel(hour=14, day_of_week=2) is None


def test_preferred_channel_no_data(tmp_path):
    tracker = _make_tracker(tmp_path)
    assert tracker.get_preferred_channel(hour=0, day_of_week=0) is None


# ---------------------------------------------------------------------------
# 5. response style — avg_length
# ---------------------------------------------------------------------------

def test_response_style_avg_length(tmp_path):
    tracker = _make_tracker(tmp_path)
    lengths = [100, 200, 300]
    for length in lengths:
        _record(tracker, hour=10, dow=0, length=length, n=1)
    style = tracker.get_response_style()
    assert style["avg_length"] == 200
    assert "formality" in style
    assert "emoji_frequency" in style
    assert 0.0 <= style["formality"] <= 1.0
    assert 0.0 <= style["emoji_frequency"] <= 1.0


def test_response_style_empty(tmp_path):
    tracker = _make_tracker(tmp_path)
    style = tracker.get_response_style()
    assert style["avg_length"] == 0
    assert style["formality"] == 0.5
    assert style["emoji_frequency"] == 0.0


# ---------------------------------------------------------------------------
# 6. engagement by topic
# ---------------------------------------------------------------------------

def test_engagement_by_topic(tmp_path):
    tracker = _make_tracker(tmp_path)
    # cli: 10 total, 8 responded
    _record(tracker, hour=10, dow=0, channel="cli", response_time=30.0, n=8)
    _record(tracker, hour=10, dow=0, channel="cli", response_time=None, n=2)
    # feishu: 5 total, 3 responded
    _record(tracker, hour=10, dow=0, channel="feishu", response_time=60.0, n=3)
    _record(tracker, hour=10, dow=0, channel="feishu", response_time=None, n=2)

    engagement = tracker.get_engagement_by_topic()
    assert pytest.approx(engagement["cli"], abs=0.01) == 0.8
    assert pytest.approx(engagement["feishu"], abs=0.01) == 0.6


# ---------------------------------------------------------------------------
# 7. total_interactions
# ---------------------------------------------------------------------------

def test_total_interactions(tmp_path):
    tracker = _make_tracker(tmp_path)
    assert tracker.total_interactions() == 0
    _record(tracker, hour=8, dow=3, n=5)
    assert tracker.total_interactions() == 5
    _record(tracker, hour=9, dow=4, n=3)
    assert tracker.total_interactions() == 8


# ---------------------------------------------------------------------------
# 8. save + load roundtrip
# ---------------------------------------------------------------------------

def test_save_load(tmp_path):
    tracker = _make_tracker(tmp_path)
    _record(tracker, hour=9, dow=1, channel="cli", response_time=60.0, n=15)
    _record(tracker, hour=9, dow=1, channel="feishu", response_time=90.0, n=5)
    tracker.save()

    tracker2 = _make_tracker(tmp_path)
    assert tracker2.total_interactions() == 20
    assert tracker2.get_preferred_channel(hour=9, day_of_week=1) == "cli"
    score = tracker2.get_receptivity(hour=9, day_of_week=1)
    assert 0.0 <= score <= 1.0


# ---------------------------------------------------------------------------
# 9. missing file doesn't crash
# ---------------------------------------------------------------------------

def test_missing_file(tmp_path):
    tracker = _make_tracker(tmp_path)  # no patterns.json exists
    assert tracker.total_interactions() == 0
    assert tracker.get_receptivity(hour=0, day_of_week=0) == 0.5
