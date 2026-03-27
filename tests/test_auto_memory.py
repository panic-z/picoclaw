from datetime import datetime
from unittest.mock import MagicMock

from picoclaw.channels.base import InboundMessage
from picoclaw.concurrency.queue import LANE_MEMORY
from picoclaw.core.config import Config
from picoclaw.memory.extractor import MemoryExtractor
from picoclaw.memory.store import MemoryResult
from picoclaw.routing.router import Router


def test_lane_memory_constant():
    assert LANE_MEMORY == "memory"


def test_config_defaults():
    config = Config()
    assert config.memory_auto_extract is True
    assert config.memory_extract_model is None
    assert config.memory_dedup_threshold == 0.85


def test_config_env_override(monkeypatch):
    monkeypatch.setenv("PICOCLAW_MEMORY_AUTO_EXTRACT", "false")
    monkeypatch.setenv("PICOCLAW_MEMORY_EXTRACT_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("PICOCLAW_MEMORY_DEDUP_THRESHOLD", "0.7")
    config = Config.load()
    assert config.memory_auto_extract is False
    assert config.memory_extract_model == "gpt-4o-mini"
    assert config.memory_dedup_threshold == 0.7


def _make_extractor(response_text='["user likes Python", "user is based in Tokyo"]',
                    existing_memories=None, threshold=0.85):
    provider = MagicMock()
    provider.chat.return_value = MagicMock(content=response_text)
    memory_store = MagicMock()
    memory_store.list_recent.return_value = existing_memories or []
    return MemoryExtractor(
        provider=provider,
        memory_store=memory_store,
        dedup_threshold=threshold,
    ), provider, memory_store


def test_extractor_saves_facts():
    extractor, provider, memory_store = _make_extractor()
    saved = extractor.extract_and_save("I live in Tokyo", "Got it!", agent_id="default")
    assert len(saved) == 2
    assert memory_store.add.call_count == 2
    calls = [c.args[0] for c in memory_store.add.call_args_list]
    assert "user likes Python" in calls
    assert "user is based in Tokyo" in calls


def test_extractor_deduplicates():
    existing = [
        MemoryResult(
            id="mem_001", text="user is based in Tokyo", score=1.0,
            source="user", timestamp=datetime.now(), agent_id="default",
        )
    ]
    extractor, provider, memory_store = _make_extractor(
        response_text='["user is in Tokyo", "user likes Python"]',
        existing_memories=existing,
        threshold=0.6,
    )
    saved = extractor.extract_and_save("I live in Tokyo", "Got it!", agent_id="default")
    # "user is in Tokyo" should be deduped against "user is based in Tokyo"
    assert len(saved) == 1
    assert saved[0] == "user likes Python"


def test_extractor_handles_bad_json():
    extractor, provider, memory_store = _make_extractor(response_text="not json")
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []
    memory_store.add.assert_not_called()


def test_extractor_handles_exception():
    provider = MagicMock()
    provider.chat.side_effect = RuntimeError("LLM down")
    memory_store = MagicMock()
    memory_store.list_recent.return_value = []
    extractor = MemoryExtractor(provider=provider, memory_store=memory_store)
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []


def test_extractor_empty_response():
    extractor, provider, memory_store = _make_extractor(response_text="[]")
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []
    memory_store.add.assert_not_called()


def test_extractor_uses_model_override():
    """Model is controlled at provider construction time, not per-call."""
    provider = MagicMock()
    provider.chat.return_value = MagicMock(content='["fact"]')
    memory_store = MagicMock()
    memory_store.list_recent.return_value = []
    extractor = MemoryExtractor(provider=provider, memory_store=memory_store)
    extractor.extract_and_save("hi", "hello", agent_id="default")
    # Provider.chat() is called with messages but no model kwarg (model is baked in provider)
    call_kwargs = provider.chat.call_args[1]
    assert "model" not in call_kwargs
    assert "messages" in call_kwargs


# ---------------------------------------------------------------------------
# Router integration tests
# ---------------------------------------------------------------------------


def _make_router(memory_extractor=None):
    binding_table = MagicMock()
    binding_table.resolve.return_value = ("default", None)
    agent_manager = MagicMock()
    agent_config = MagicMock()
    agent_config.dm_scope = "per-peer"
    agent_manager.get_config.return_value = agent_config
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response text"
    mock_loop.messages = []
    mock_loop.tools = {}
    agent_manager.create_agent_loop.return_value = mock_loop
    store = MagicMock()
    store.get_or_create_session.return_value = "sess1"
    store.load_session.return_value = []
    command_handler = MagicMock()
    command_handler.parse.return_value = MagicMock(handled=False)
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, agent_id="default": command_handler,
    )
    if memory_extractor:
        router.set_memory_extractor(memory_extractor)
    return router, mock_loop


def _make_inbound(text="hello", is_command=False):
    return InboundMessage(
        text=("/help" if is_command else text),
        sender_id="user1",
        channel="cli",
        account_id="user1",
        peer_id="peer1",
        raw={},
    )


def test_router_fires_extraction_after_turn():
    extractor = MagicMock()
    router, _ = _make_router(memory_extractor=extractor)
    router.route(_make_inbound("I love Python"))
    extractor.extract_and_save.assert_called_once_with(
        user_message="I love Python",
        agent_response="response text",
        agent_id="default",
    )


def test_router_skips_extraction_for_commands():
    """Commands return handled=True in real CommandHandler — extraction never fires."""
    extractor = MagicMock()
    binding_table = MagicMock()
    binding_table.resolve.return_value = ("default", None)
    agent_manager = MagicMock()
    agent_config = MagicMock()
    agent_config.dm_scope = "per-peer"
    agent_manager.get_config.return_value = agent_config
    store = MagicMock()
    store.get_or_create_session.return_value = "sess1"
    store.load_session.return_value = []
    # Real CommandHandler returns handled=True for /commands — simulate that
    command_handler = MagicMock()
    command_handler.parse.return_value = MagicMock(handled=True, output="/help response")
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, agent_id="default": command_handler,
    )
    router.set_memory_extractor(extractor)
    router.route(_make_inbound(is_command=True))
    extractor.extract_and_save.assert_not_called()


def test_router_skips_extraction_when_no_extractor():
    router, _ = _make_router()  # no extractor
    # Should not raise
    router.route(_make_inbound("hello"))


def test_router_skips_extraction_for_announce():
    extractor = MagicMock()
    router, _ = _make_router(memory_extractor=extractor)
    inbound = InboundMessage(
        text="child result",
        sender_id="user1",
        channel="internal",
        account_id="user1",
        peer_id="peer1",
        raw={},
        target_session_key="agent:default:direct:user1",
    )
    # _route_announce path — patch it to avoid full setup
    router._route_announce = MagicMock(return_value="ok")
    router.route(inbound)
    extractor.extract_and_save.assert_not_called()
