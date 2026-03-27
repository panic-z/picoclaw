"""Phase 3 integration tests — PatternTracker, SentimentSignal, AdaptiveToneEngine, consolidation."""
from __future__ import annotations

from unittest.mock import MagicMock


from picoclaw.adaptive import PatternTracker, SentimentSignal, NotificationBudget, BudgetConfig, AdaptiveToneEngine
from picoclaw.memory.consolidation import MemoryConsolidator


# ---------------------------------------------------------------------------
# Test 1: PatternTracker wired to Router — record_interaction called on route()
# ---------------------------------------------------------------------------

def test_pattern_tracker_wired_to_router(tmp_path):
    """After set_pattern_tracker(), router.route() should call record_interaction."""
    from picoclaw.routing.router import Router
    from picoclaw.channels.base import InboundMessage

    # Minimal stubs
    binding_table = MagicMock()
    binding_table.resolve.return_value = ("default", None)

    agent_config = MagicMock()
    agent_config.dm_scope = "per-peer"

    agent_manager = MagicMock()
    agent_manager.get_config.return_value = agent_config
    agent_loop = MagicMock()
    agent_loop.run.return_value = "pong"
    agent_loop.messages = []
    agent_loop.tools = {}
    agent_manager.create_agent_loop.return_value = agent_loop

    store = MagicMock()
    store.get_or_create_session.return_value = "sess-1"
    store.load_session.return_value = []

    def noop_factory(messages, agent_id="default"):
        cmd = MagicMock()
        result = MagicMock()
        result.handled = False
        cmd.parse.return_value = result
        return cmd

    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=noop_factory,
    )

    tracker = MagicMock(spec=PatternTracker)
    tracker.get_response_style.return_value = {"avg_length": 100, "formality": 0.5, "emoji_frequency": 0.0}
    sentiment = MagicMock(spec=SentimentSignal)
    sentiment.score.return_value = 0.0

    router.set_pattern_tracker(tracker, sentiment)

    inbound = InboundMessage(
        text="hello",
        sender_id="user1",
        channel="cli",
        account_id="acc1",
        peer_id="peer1",
        raw={},
    )
    response = router.route(inbound)

    assert response == "pong"
    tracker.record_interaction.assert_called_once()
    call_kwargs = tracker.record_interaction.call_args[1]
    assert call_kwargs["channel"] == "cli"
    assert call_kwargs["message_length"] == len("hello")
    assert call_kwargs["sentiment_signal"] == 0.0


# ---------------------------------------------------------------------------
# Test 2: Sentiment backoff keyword → negative score passed to tracker
# ---------------------------------------------------------------------------

def test_sentiment_used_in_recording(tmp_path):
    """Backoff keyword in message → sentiment_score < 0 passed to tracker."""
    from picoclaw.routing.router import Router
    from picoclaw.channels.base import InboundMessage

    binding_table = MagicMock()
    binding_table.resolve.return_value = ("default", None)

    agent_config = MagicMock()
    agent_config.dm_scope = "per-peer"

    agent_manager = MagicMock()
    agent_manager.get_config.return_value = agent_config
    agent_loop = MagicMock()
    agent_loop.run.return_value = "ok"
    agent_loop.messages = []
    agent_loop.tools = {}
    agent_manager.create_agent_loop.return_value = agent_loop

    store = MagicMock()
    store.get_or_create_session.return_value = "sess-2"
    store.load_session.return_value = []

    def noop_factory(messages, agent_id="default"):
        cmd = MagicMock()
        result = MagicMock()
        result.handled = False
        cmd.parse.return_value = result
        return cmd

    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=noop_factory,
    )

    tracker = MagicMock(spec=PatternTracker)
    tracker.get_response_style.return_value = {"avg_length": 100, "formality": 0.5, "emoji_frequency": 0.0}
    # Use real SentimentSignal so we verify the actual score is negative
    sentiment = SentimentSignal()

    router.set_pattern_tracker(tracker, sentiment)

    inbound = InboundMessage(
        text="busy right now, stop messaging me",
        sender_id="user1",
        channel="cli",
        account_id="acc1",
        peer_id="peer1",
        raw={},
    )
    router.route(inbound)

    tracker.record_interaction.assert_called_once()
    call_kwargs = tracker.record_interaction.call_args[1]
    assert call_kwargs["sentiment_signal"] < 0, (
        f"Expected negative sentiment for backoff message, got {call_kwargs['sentiment_signal']}"
    )


# ---------------------------------------------------------------------------
# Test 3: PromptBuilder with real tone_engine → build() output contains header
# ---------------------------------------------------------------------------

def test_tone_engine_in_prompt_builder(tmp_path):
    """PromptBuilder with real tone_engine → build() output contains 'Current Interaction Context'."""
    from picoclaw.core.prompt_builder import PromptBuilder

    bootstrap_loader = MagicMock()
    bootstrap_loader.get.return_value = ""
    bootstrap_loader.get_content.return_value = ""
    bootstrap_loader.sections = {}

    memory_store = MagicMock()
    memory_store.search.return_value = []

    skills_manager = MagicMock()
    skills_manager.get_skill_context.return_value = ""

    tracker = PatternTracker(tmp_path)
    budget = NotificationBudget(BudgetConfig(daily_budget=10, cooldown_seconds=0))
    tone_engine = AdaptiveToneEngine(tracker, budget)

    builder = PromptBuilder(
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        skills_manager=skills_manager,
        memory_top_k=3,
        memory_decay_rate=0.01,
        tone_engine=tone_engine,
    )

    result = builder.build(user_message="hello", channel="cli", agent_id="default", mode="full")
    assert "Current Interaction Context" in result, (
        f"Expected 'Current Interaction Context' in prompt output.\nGot:\n{result}"
    )


# ---------------------------------------------------------------------------
# Test 4: Budget status shows correct sent count in tone section
# ---------------------------------------------------------------------------

def test_budget_status_in_tone(tmp_path):
    """After 5 sends, tone section shows correct proactive count."""
    tracker = PatternTracker(tmp_path)
    budget = NotificationBudget(BudgetConfig(daily_budget=10, cooldown_seconds=0))

    for _ in range(5):
        budget.record_sent("general")

    tone_engine = AdaptiveToneEngine(tracker, budget)
    section = tone_engine.build_context_section("cli")

    assert "5/10" in section or "5/" in section, (
        f"Expected '5/10' in tone section.\nGot:\n{section}"
    )


# ---------------------------------------------------------------------------
# Test 5: MemoryConsolidator.run_daily() promotes working entry to episodic
# ---------------------------------------------------------------------------

def test_consolidator_run_daily(tmp_path):
    """MemoryConsolidator.run_daily() with a working-tier memory promotes to episodic."""
    from picoclaw.memory import MemoryStore

    store = MemoryStore(base_dir=tmp_path)

    # Add a working memory entry (today's date, access_count >= 1 for heuristic promotion)
    mem_id = store.add(
        text="User prefers dark mode",
        source="test",
        agent_id="default",
        tier="working",
    )
    # Increment access count so heuristic promotes it
    store._access_counts[mem_id] = 1

    consolidator = MemoryConsolidator(store)
    promoted = consolidator.run_daily(agent_id="default")

    assert promoted >= 1, f"Expected at least 1 promotion, got {promoted}"

    # Verify at least one episodic entry was created
    episodic_entries = store._load_episodic_entries()
    texts = [e["text"] for e in episodic_entries]
    assert any("dark mode" in t for t in texts), (
        f"Expected promoted episodic entry with 'dark mode', got: {texts}"
    )
