import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from picoclaw.routing import Router, BindingTable, Binding, load_bindings_from_yaml
from picoclaw.agents import AgentManager, AgentConfig
from picoclaw.channels.base import InboundMessage
from picoclaw.sessions import SessionStore
from picoclaw.core.config import Config


@pytest.fixture
def full_setup(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    
    # Setup agents
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna", dm_scope="per-peer"))
    agent_manager.add_agent(AgentConfig(id="sage", name="Sage", dm_scope="per-channel-peer"))
    
    # Setup bindings
    binding_table = BindingTable()
    binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))
    binding_table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    binding_table.add(Binding("luna", tier=1, match_key="peer_id", match_value="cli:vip-user"))
    
    store = SessionStore(tmp_path)
    
    return {
        "config": config,
        "agent_manager": agent_manager,
        "binding_table": binding_table,
        "store": store,
    }


def test_full_routing_flow(full_setup):
    router = Router(
        binding_table=full_setup["binding_table"],
        agent_manager=full_setup["agent_manager"],
        store=full_setup["store"],
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(parse=MagicMock(return_value=MagicMock(handled=False))),
    )
    
    with patch.object(full_setup["agent_manager"], 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Response"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        # CLI user -> default
        inbound = InboundMessage(text="hi", sender_id="user1", channel="cli", peer_id="user1")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "default"
        
        # Feishu user -> sage
        inbound = InboundMessage(text="hi", sender_id="user1", channel="feishu", peer_id="user1")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "sage"
        
        # VIP CLI user -> luna
        inbound = InboundMessage(text="hi", sender_id="vip-user", channel="cli", peer_id="vip-user")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "luna"


def test_dm_scope_session_isolation(full_setup):
    store = full_setup["store"]
    
    # per-peer: same session regardless of channel
    from picoclaw.routing.session_key import build_session_key
    
    key1 = build_session_key("luna", "cli", "acc1", "user1", "per-peer")
    key2 = build_session_key("luna", "feishu", "acc2", "user1", "per-peer")
    assert key1 == key2  # Same user, same session
    
    # per-channel-peer: different session per channel
    key1 = build_session_key("sage", "cli", "acc1", "user1", "per-channel-peer")
    key2 = build_session_key("sage", "feishu", "acc2", "user1", "per-channel-peer")
    assert key1 != key2  # Different channels, different sessions
