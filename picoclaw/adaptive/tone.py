"""
AdaptiveToneEngine — generates dynamic interaction context for system prompt Layer 8.
"""

from __future__ import annotations

import datetime
import logging

log = logging.getLogger(__name__)

class AdaptiveToneEngine:
    """
    Generates a dynamic interaction context section for injection into the system prompt.
    Reads from PatternTracker and NotificationBudget to produce a tone recommendation.
    """

    def __init__(
        self,
        pattern_tracker,  # PatternTracker instance or None
        budget,           # NotificationBudget instance or None
    ) -> None:
        self.pattern_tracker = pattern_tracker
        self.budget = budget

    def build_context_section(
        self,
        channel: str,
        *,
        idle_seconds: float | None = None,
        just_returned: bool = False,
    ) -> str:
        """
        Returns a markdown string to inject into system prompt as 'Current Interaction Context'.
        """
        now = datetime.datetime.now().astimezone()
        day_of_week = now.strftime("%A")
        time_str = now.strftime("%H:%M")
        timezone = now.strftime("%Z") or now.strftime("%z")

        lines: list[str] = []
        lines.append(f"- Time: {day_of_week} {time_str} ({timezone})")

        receptivity: float | None = None
        avg_length: int = 0
        preferred_channel: str | None = None

        if self.pattern_tracker is not None:
            try:
                receptivity = self.pattern_tracker.get_receptivity(now.hour, now.weekday())
                preferred_channel = self.pattern_tracker.get_preferred_channel(now.hour, now.weekday())
                style = self.pattern_tracker.get_response_style()
                avg_length = style.get("avg_length", 0)
                formality = style.get("formality", 0.5)
                emoji_frequency = style.get("emoji_frequency", 0.0)

                label = _receptivity_label(receptivity)
                lines.append(f"- User receptivity: {receptivity:.0%} ({label})")
                lines.append(f"- Preferred channel now: {preferred_channel or channel}")
                lines.append(f"- Recent interaction style: {_style_summary(avg_length, formality, emoji_frequency)}")
            except Exception:
                log.warning("PatternTracker error in tone engine", exc_info=True)

        consecutive_ignores = 0
        if self.budget is not None:
            try:
                status = self.budget.get_status()
                consecutive_ignores = status.get("consecutive_ignores", 0)
                daily_sent = status.get("daily_sent", 0)
                daily_remaining = status.get("daily_remaining", 0)
                effective_budget = daily_sent + daily_remaining
                cooldown = status.get("cooldown_remaining_seconds", 0.0)
                lines.append(
                    f"- Proactive messages today: {daily_sent}/{effective_budget}"
                    f" (cooldown: {cooldown:.0f}s remaining)"
                )
                lines.append(f"- Consecutive ignores: {consecutive_ignores}")
            except Exception:
                log.warning("NotificationBudget error in tone engine", exc_info=True)

        tone = _tone_recommendation(
            receptivity=receptivity,
            avg_length=avg_length,
            idle_seconds=idle_seconds,
            just_returned=just_returned,
            consecutive_ignores=consecutive_ignores,
        )
        lines.append(f"- Suggested tone: {tone}")

        body = "\n".join(lines)
        return f"## Current Interaction Context\n{body}"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _receptivity_label(score: float) -> str:
    if score >= 0.7:
        return "high"
    if score >= 0.4:
        return "medium"
    return "low"


def _style_summary(avg_length: int, formality: float, emoji_frequency: float) -> str:
    length_desc = "concise" if avg_length <= 80 else "verbose"
    tone_desc = "formal" if formality >= 0.6 else "casual"
    base = f"{length_desc} (avg {avg_length} chars), {tone_desc} tone"
    if emoji_frequency > 0.2:
        base += ", uses emoji"
    return base


def _tone_recommendation(
    *,
    receptivity: float | None,
    avg_length: int,
    idle_seconds: float | None,
    just_returned: bool,
    consecutive_ignores: int,
) -> str:
    # Priority order matters — specific conditions first
    if just_returned:
        return "Welcome back — provide a brief summary of what happened"

    if consecutive_ignores >= 2:
        return "Back off — reduce proactive frequency"

    if receptivity is not None and receptivity < 0.4:
        return "Minimal — only urgent items"

    if idle_seconds is not None and idle_seconds > 10800 and receptivity is not None and receptivity >= 0.7:
        return "Gentle check-in tone"

    if receptivity is not None and receptivity >= 0.7:
        if avg_length > 100:
            return "Conversational and detailed"
        return "Concise and direct"

    return "Balanced"
