"""Tests for AdaptiveToneEngine — Phase 3 Task 5."""

from __future__ import annotations

from unittest.mock import MagicMock


from picoclaw.adaptive.tone import AdaptiveToneEngine


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tracker(
    receptivity: float = 0.5,
    avg_length: int = 80,
    formality: float = 0.5,
    emoji_frequency: float = 0.0,
    preferred_channel: str | None = "cli",
) -> MagicMock:
    tracker = MagicMock()
    tracker.get_receptivity.return_value = receptivity
    tracker.get_preferred_channel.return_value = preferred_channel
    tracker.get_response_style.return_value = {
        "avg_length": avg_length,
        "formality": formality,
        "emoji_frequency": emoji_frequency,
    }
    return tracker


def _make_budget(
    daily_sent: int = 2,
    effective_budget: int = 5,
    cooldown_remaining: float = 0.0,
    consecutive_ignores: int = 0,
) -> MagicMock:
    budget = MagicMock()
    budget.get_status.return_value = {
        "daily_sent": daily_sent,
        "daily_remaining": effective_budget - daily_sent,
        "cooldown_remaining_seconds": cooldown_remaining,
        "consecutive_ignores": consecutive_ignores,
        "penalty_active": False,
        "category_counts": {},
    }
    return budget


# ---------------------------------------------------------------------------
# 1. No trackers — graceful degradation
# ---------------------------------------------------------------------------

def test_build_context_section_no_trackers():
    engine = AdaptiveToneEngine(pattern_tracker=None, budget=None)
    result = engine.build_context_section("cli")
    assert result  # non-empty
    assert "Current Interaction Context" in result
    assert "Time:" in result


# ---------------------------------------------------------------------------
# 2. High receptivity + long messages → Conversational and detailed
# ---------------------------------------------------------------------------

def test_high_receptivity_long_messages():
    tracker = _make_tracker(receptivity=0.8, avg_length=150)
    engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=None)
    result = engine.build_context_section("cli")
    assert "Conversational and detailed" in result


# ---------------------------------------------------------------------------
# 3. Low receptivity → Minimal
# ---------------------------------------------------------------------------

def test_low_receptivity():
    tracker = _make_tracker(receptivity=0.3)
    engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=None)
    result = engine.build_context_section("cli")
    assert "Minimal" in result


# ---------------------------------------------------------------------------
# 4. just_returned=True → Welcome back
# ---------------------------------------------------------------------------

def test_just_returned():
    tracker = _make_tracker(receptivity=0.6)
    engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=None)
    result = engine.build_context_section("cli", just_returned=True)
    assert "Welcome back" in result


# ---------------------------------------------------------------------------
# 5. idle_seconds > 10800 + high receptivity → Gentle check-in
# ---------------------------------------------------------------------------

def test_idle_check_in():
    tracker = _make_tracker(receptivity=0.8)
    engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=None)
    result = engine.build_context_section("cli", idle_seconds=12000)
    assert "Gentle check-in" in result


# ---------------------------------------------------------------------------
# 6. consecutive_ignores >= 2 → Back off
# ---------------------------------------------------------------------------

def test_consecutive_ignores():
    tracker = _make_tracker(receptivity=0.6)
    budget = _make_budget(consecutive_ignores=2)
    engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=budget)
    result = engine.build_context_section("cli")
    assert "Back off" in result


# ---------------------------------------------------------------------------
# 7. budget present → "Proactive messages today:" line in output
# ---------------------------------------------------------------------------

def test_budget_injected():
    budget = _make_budget(daily_sent=3, effective_budget=10)
    engine = AdaptiveToneEngine(pattern_tracker=None, budget=budget)
    result = engine.build_context_section("cli")
    assert "Proactive messages today:" in result


# ---------------------------------------------------------------------------
# 8. PromptBuilder with tone_engine → build() includes "Current Interaction Context"
# ---------------------------------------------------------------------------

def test_prompt_builder_layer8(tmp_path):
    from picoclaw.core.prompt_builder import PromptBuilder
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.memory.store import MemoryStore
    from picoclaw.skills.discovery import SkillsManager

    (tmp_path / "IDENTITY.md").write_text("You are helpful.")
    bootstrap = BootstrapLoader(tmp_path)
    memory = MemoryStore(tmp_path)
    skills = SkillsManager(skill_dirs=[], base_dir=tmp_path)

    tracker = _make_tracker(receptivity=0.7, avg_length=60)
    budget = _make_budget()
    tone_engine = AdaptiveToneEngine(pattern_tracker=tracker, budget=budget)

    pb = PromptBuilder(
        bootstrap_loader=bootstrap,
        memory_store=memory,
        skills_manager=skills,
        tone_engine=tone_engine,
    )
    prompt = pb.build(agent_id="default", channel="cli", user_message="hello")
    assert "Current Interaction Context" in prompt


# ---------------------------------------------------------------------------
# 9. PromptBuilder without tone_engine — backward compat, no crash
# ---------------------------------------------------------------------------

def test_prompt_builder_no_tone(tmp_path):
    from picoclaw.core.prompt_builder import PromptBuilder
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.memory.store import MemoryStore
    from picoclaw.skills.discovery import SkillsManager

    (tmp_path / "IDENTITY.md").write_text("You are helpful.")
    bootstrap = BootstrapLoader(tmp_path)
    memory = MemoryStore(tmp_path)
    skills = SkillsManager(skill_dirs=[], base_dir=tmp_path)

    pb = PromptBuilder(
        bootstrap_loader=bootstrap,
        memory_store=memory,
        skills_manager=skills,
    )
    prompt = pb.build(agent_id="default", channel="cli", user_message="hello")
    assert "You are helpful." in prompt
    assert "Current Interaction Context" not in prompt
