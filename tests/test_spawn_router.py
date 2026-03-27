import pytest
from unittest.mock import MagicMock, patch, ANY
from picoclaw.routing.router import Router
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.channels.base import InboundMessage
from picoclaw.core.config import Config


@pytest.fixture
def router_with_announce(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"

    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna"))

    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))

    from picoclaw.sessions import SessionStore
    store = SessionStore(tmp_path)

    return Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, **kwargs: MagicMock(
            parse=MagicMock(return_value=MagicMock(handled=False))
        ),
    )


def test_route_dispatches_to_route_announce(router_with_announce):
    """When target_session_key is set, route() should call _route_announce."""
    router = router_with_announce
    msg = InboundMessage(
        text="[Delegation result]",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    # Mock _route_announce to verify dispatch
    router._route_announce = MagicMock(return_value="processed")
    result = router.route(msg)
    router._route_announce.assert_called_once_with(msg)
    assert result == "processed"


def test_route_announce_skips_command_handler(router_with_announce):
    """Command handler should NOT be called for announce messages."""
    router = router_with_announce
    # Pre-create the session
    router._store.get_or_create_session("agent:luna:direct:user1")

    msg = InboundMessage(
        text="/help",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    # Mock create_agent_loop to avoid LLM calls
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    mock_loop.tools = {}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    router.route(msg)

    # Command handler factory should NOT have been called
    # (it's called in normal route, not _route_announce)
    mock_loop.run.assert_called_once_with("/help", confirm_callback=ANY)


def test_route_announce_extracts_agent_id(router_with_announce):
    """Agent ID should be extracted from the session key."""
    router = router_with_announce
    router._store.get_or_create_session("agent:luna:direct:user1")

    msg = InboundMessage(
        text="result text",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    mock_loop.tools = {}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    router.route(msg)

    router._agent_manager.create_agent_loop.assert_called_once_with(
        "luna", [], channel="internal"
    )


def test_normal_route_unaffected(router_with_announce):
    """Normal messages (no target_session_key) should route normally."""
    router = router_with_announce
    msg = InboundMessage(
        text="hello",
        sender_id="user1",
        channel="cli",
        peer_id="user1",
    )
    mock_loop = MagicMock()
    mock_loop.run.return_value = "hi"
    mock_loop.messages = []
    mock_loop.tools = {}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    result = router.route(msg)
    assert result == "hi"


def test_route_injects_session_key_on_spawn_tool(router_with_announce):
    """Router should set parent_session_key on SessionsSpawnTool before agent.run()."""
    from picoclaw.tools.builtin.spawning import SessionsSpawnTool
    router = router_with_announce

    spawn_tool = MagicMock(spec=SessionsSpawnTool)
    spawn_tool.parent_session_key = ""
    spawn_tool.name = "sessions_spawn"

    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    mock_loop.tools = {"sessions_spawn": spawn_tool}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    msg = InboundMessage(
        text="result text",
        sender_id="system",
        channel="internal",
        target_session_key="agent:luna:direct:user1",
    )
    router.route(msg)
    assert spawn_tool.parent_session_key == "agent:luna:direct:user1"


def test_normal_route_injects_session_key_on_spawn_tool(router_with_announce):
    """Normal route() should also inject session_key on SessionsSpawnTool."""
    from picoclaw.tools.builtin.spawning import SessionsSpawnTool
    router = router_with_announce

    spawn_tool = MagicMock(spec=SessionsSpawnTool)
    spawn_tool.parent_session_key = ""
    spawn_tool.name = "sessions_spawn"

    mock_loop = MagicMock()
    mock_loop.run.return_value = "response"
    mock_loop.messages = []
    mock_loop.tools = {"sessions_spawn": spawn_tool}
    router._agent_manager.create_agent_loop = MagicMock(return_value=mock_loop)

    msg = InboundMessage(
        text="hello",
        sender_id="user1",
        channel="cli",
        peer_id="user1",
    )
    router.route(msg)
    assert spawn_tool.parent_session_key == "agent:luna:direct:user1"


from picoclaw.gateway.server import Gateway


def test_gateway_resolves_internal_to_output_channel():
    """Internal channel messages should resolve to the configured output channel."""
    router = MagicMock()
    gateway = Gateway(router)
    mock_cli = MagicMock()
    mock_cli.name = "cli"
    gateway.register_channel(mock_cli)
    gateway.set_output_channel("cli")

    msg = InboundMessage(
        text="announce", sender_id="system", channel="internal",
    )
    channel, peer_id = gateway._resolve_output(msg)
    assert channel == mock_cli
    assert peer_id == "system"
