import pytest
from unittest.mock import MagicMock, patch
from picoclaw.routing.router import Router
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.channels.base import InboundMessage
from picoclaw.core.config import Config


@pytest.fixture
def setup_router(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna", dm_scope="per-peer"))
    agent_manager.add_agent(AgentConfig(id="sage", name="Sage", dm_scope="per-channel-peer"))
    
    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    binding_table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    
    from picoclaw.sessions import SessionStore
    store = SessionStore(tmp_path)
    
    return Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(parse=MagicMock(return_value=MagicMock(handled=False))),
    )


def test_router_resolves_to_default(setup_router):
    router = setup_router
    inbound = InboundMessage(text="hello", sender_id="user1", channel="cli", peer_id="user1")
    
    with patch.object(router._agent_manager, 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Hi!"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        response = router.route(inbound)
        
        mock_create.assert_called_once()
        assert mock_create.call_args[0][0] == "luna"  # Default agent


def test_router_resolves_to_channel_binding(setup_router):
    router = setup_router
    inbound = InboundMessage(text="hello", sender_id="user1", channel="feishu", peer_id="user1")
    
    with patch.object(router._agent_manager, 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Hi!"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        response = router.route(inbound)
        
        assert mock_create.call_args[0][0] == "sage"  # Feishu channel binding


def test_route_passes_agent_id_to_command_handler(setup_router, tmp_path):
    """CommandHandler factory is called with agent_id keyword arg."""
    from picoclaw.sessions import SessionStore

    received = {}

    def factory(messages, agent_id="default"):
        received["agent_id"] = agent_id
        result = MagicMock()
        result.handled = True
        result.output = "handled"
        return result

    router = Router(
        binding_table=setup_router._binding_table,
        agent_manager=setup_router._agent_manager,
        store=SessionStore(tmp_path),
        tools=[],
        command_handler_factory=factory,
    )
    msg = InboundMessage(text="/help", sender_id="u1", channel="cli", peer_id="p1")
    router.route(msg)
    assert "agent_id" in received
    assert isinstance(received["agent_id"], str)


def test_route_passes_channel_to_create_agent_loop(setup_router, tmp_path):
    """create_agent_loop is called with channel from the inbound message."""
    from picoclaw.sessions import SessionStore

    captured = {}

    def capturing_create(agent_id, tools, channel="cli"):
        captured["channel"] = channel
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Hi!"
        mock_agent.messages = []
        return mock_agent

    router = Router(
        binding_table=setup_router._binding_table,
        agent_manager=setup_router._agent_manager,
        store=SessionStore(tmp_path),
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(parse=MagicMock(return_value=MagicMock(handled=False))),
    )

    with patch.object(router._agent_manager, 'create_agent_loop', side_effect=capturing_create):
        msg = InboundMessage(text="hello", sender_id="u1", channel="feishu", peer_id="p1")
        router.route(msg)

    assert captured.get("channel") == "feishu"
