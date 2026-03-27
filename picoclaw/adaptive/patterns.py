"""
PatternTracker — lightweight statistical model of user behaviour.

Persists aggregated data to {base_dir}/patterns.json.
No raw conversation data stored — only rolling statistics.
"""

from __future__ import annotations

import datetime
import json
import os
import threading
from collections import deque
from pathlib import Path
from typing import Any


_FILE_NAME = "patterns.json"
_STORAGE_VERSION = 1
_STYLE_WINDOW_SIZE = 50
_COLD_START_THRESHOLD = 10          # minimum slot interactions before returning a real score
_CHANNEL_MIN_INTERACTIONS = 5       # minimum slot interactions before returning preferred channel
_LATENCY_BASELINE = 300.0           # 5-minute baseline for normalisation


def _slot_key(hour: int, day_of_week: int) -> str:
    return f"{hour}_{day_of_week}"


def _slot_from_timestamp(ts: float) -> tuple[int, int]:
    dt = datetime.datetime.fromtimestamp(ts)
    return dt.hour, dt.weekday()  # weekday(): 0=Monday … 6=Sunday


class PatternTracker:
    """
    Lightweight statistical model of user behaviour.
    Persists aggregated data to {base_dir}/patterns.json.
    No raw conversation data stored — only rolling statistics.
    """

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = Path(base_dir)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._file = self._base_dir / _FILE_NAME
        self._lock = threading.Lock()

        # --- mutable state ---
        self._total: int = 0
        # slot → {"count": int, "response_count": int, "total_latency": float}
        self._grid: dict[str, dict[str, Any]] = {}
        # slot → {channel: count}
        self._channel_grid: dict[str, dict[str, int]] = {}
        # rolling window of last 50 style samples
        self._style_window: deque[dict[str, Any]] = deque(maxlen=_STYLE_WINDOW_SIZE)
        # channel → {"total": int, "responded": int}
        self._channel_engagement: dict[str, dict[str, int]] = {}

        self.load()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record_interaction(
        self,
        timestamp: float,
        channel: str,
        response_time_seconds: float | None,
        message_length: int,
        sentiment_signal: float,
    ) -> None:
        """Update rolling statistics and auto-save."""
        hour, dow = _slot_from_timestamp(timestamp)
        key = _slot_key(hour, dow)

        with self._lock:
            # grid
            slot = self._grid.setdefault(key, {"count": 0, "response_count": 0, "total_latency": 0.0})
            slot["count"] += 1
            if response_time_seconds is not None:
                slot["response_count"] += 1
                slot["total_latency"] += response_time_seconds

            # channel grid
            cslot = self._channel_grid.setdefault(key, {})
            cslot[channel] = cslot.get(channel, 0) + 1

            # style window
            word_count = max(1, message_length // 5)
            self._style_window.append({
                "length": message_length,
                "has_emoji": _detect_emoji_signal(sentiment_signal),
                "word_count": word_count,
            })

            # channel engagement
            eng = self._channel_engagement.setdefault(channel, {"total": 0, "responded": 0})
            eng["total"] += 1
            if response_time_seconds is not None:
                eng["responded"] += 1

            self._total += 1
            self._save_unlocked()

    def get_receptivity(self, hour: int, day_of_week: int) -> float:
        """
        Returns 0.0–1.0.
        Cold start (< 10 interactions at this slot) → 0.5.
        Formula: response_rate * (1 / (1 + avg_latency_normalized))
        """
        key = _slot_key(hour, day_of_week)
        with self._lock:
            slot = self._grid.get(key)
            if slot is None or slot["count"] < _COLD_START_THRESHOLD:
                return 0.5
            count = slot["count"]
            response_count = slot["response_count"]
            total_latency = slot["total_latency"]

        response_rate = response_count / count
        if response_count > 0:
            avg_latency = total_latency / response_count
        else:
            avg_latency = 0.0
        avg_latency_norm = avg_latency / _LATENCY_BASELINE
        receptivity = response_rate * (1.0 / (1.0 + avg_latency_norm))
        return max(0.0, min(1.0, receptivity))

    def get_preferred_channel(self, hour: int, day_of_week: int) -> str | None:
        """
        Returns the most-used channel at this hour/day slot,
        or None if < 5 total interactions at this slot.
        """
        key = _slot_key(hour, day_of_week)
        with self._lock:
            slot_grid = self._grid.get(key)
            if slot_grid is None or slot_grid["count"] < _CHANNEL_MIN_INTERACTIONS:
                return None
            channel_counts = self._channel_grid.get(key, {})
            if not channel_counts:
                return None
            return max(channel_counts, key=lambda c: channel_counts[c])

    def get_response_style(self) -> dict:
        """
        Returns {"avg_length": int, "formality": float, "emoji_frequency": float}
        Uses rolling window of last 50 interactions.
        """
        with self._lock:
            if not self._style_window:
                return {"avg_length": 0, "formality": 0.5, "emoji_frequency": 0.0}

            lengths = [s["length"] for s in self._style_window]
            avg_length = int(sum(lengths) / len(lengths))

            emoji_hits = sum(1 for s in self._style_window if s["has_emoji"])
            emoji_frequency = emoji_hits / len(self._style_window)

            # Formality proxy: avg word length (longer words → more formal).
            # avg_word_length in chars = avg_length / avg_word_count
            word_counts = [s["word_count"] for s in self._style_window]
            avg_word_count = sum(word_counts) / len(word_counts)
            avg_word_len = avg_length / max(avg_word_count, 1)
            # Normalise: 4 chars = casual (0.0), 8+ chars = formal (1.0)
            formality = max(0.0, min(1.0, (avg_word_len - 4.0) / 4.0))

        return {
            "avg_length": avg_length,
            "formality": round(formality, 4),
            "emoji_frequency": round(emoji_frequency, 4),
        }

    def get_engagement_by_topic(self) -> dict[str, float]:
        """
        Returns {channel: engagement_rate} where
        engagement_rate = interactions_with_response / total_interactions.
        """
        with self._lock:
            snapshot = dict(self._channel_engagement)
        result: dict[str, float] = {}
        for channel, eng in snapshot.items():
            total = eng["total"]
            if total == 0:
                result[channel] = 0.0
            else:
                result[channel] = eng["responded"] / total
        return result

    def total_interactions(self) -> int:
        with self._lock:
            return self._total

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self) -> None:
        with self._lock:
            self._save_unlocked()

    def _save_unlocked(self) -> None:
        """Write patterns.json atomically. Must be called while holding self._lock."""
        data: dict[str, Any] = {
            "version": _STORAGE_VERSION,
            "total_interactions": self._total,
            "grid": self._grid,
            "channel_grid": self._channel_grid,
            "style_window": list(self._style_window),
            "channel_engagement": self._channel_engagement,
        }
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(self._file))

    def load(self) -> None:
        with self._lock:
            if not self._file.exists():
                return
            try:
                raw = json.loads(self._file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return

            self._total = raw.get("total_interactions", 0)
            self._grid = raw.get("grid", {})
            self._channel_grid = raw.get("channel_grid", {})
            self._channel_engagement = raw.get("channel_engagement", {})
            window_data = raw.get("style_window", [])
            self._style_window = deque(window_data, maxlen=_STYLE_WINDOW_SIZE)


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _detect_emoji_signal(sentiment_signal: float) -> bool:
    """
    Approximate emoji presence from sentiment signal.
    Strong positive or strong negative sentiment correlates with emoji use.
    This is a heuristic for the style window — real emoji detection would
    require the raw message text, which we deliberately don't store.
    """
    return abs(sentiment_signal) > 0.5


def _has_emoji(message_length: int, sentiment_signal: float, _length: int) -> bool:
    return _detect_emoji_signal(sentiment_signal)
