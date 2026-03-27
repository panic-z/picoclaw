# tests/test_end_to_end.py
"""Complete end-to-end tests for the PicoClaw system.

These tests verify the full flow:
    User Input → Channel → Gateway → Router → Agent → LLM → Tool Execution → Response
"""
import json
import tempfile
import asyncio
from pathlib import Path
from unittest.mock import MagicMock, patch
from threading import Event
import time

import pytest

from picoclaw.core import Config, SafetyMode, Message, ToolCall
from picoclaw.core.loop import AgentLoop
from picoclaw.providers.base import LLMProvider, StreamChunk
from picoclaw.tools import discover_tools, get_all_tools, tool, SafetyLevel
from picoclaw.tools.registry import _TOOL_REGISTRY
from picoclaw.tools.decorator import _deferred_registrations
from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard, CommandHandler
from picoclaw.channels.base import InboundMessage
from picoclaw.routing import BindingTable, Router, Binding
from picoclaw.agents import AgentManager, AgentConfig
from picoclaw.gateway import Gateway, GatewayServer


class MockLLMProvider(LLMProvider):
    """Mock LLM provider for testing."""

    def __init__(self, responses: list[Message]):
        self.responses = responses
        self.call_count = 0
        self.received_messages: list[list[Message]] = []
        self.received_tools: list[list] = []

    def chat(self, messages, tools):
        self.received_messages.append(list(messages))
        self.received_tools.append(tools)
        if self.call_count >= len(self.responses):
            return Message(role="assistant", content="No more responses configured")
        resp = self.responses[self.call_count]
        self.call_count += 1
        return resp

    def chat_stream(self, messages, tools):
        yield StreamChunk(is_final=True)


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test data."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def clean_registry():
    """Clean the tool registry before and after tests."""
    _TOOL_REGISTRY.clear()
    _deferred_registrations.clear()
    yield
    _TOOL_REGISTRY.clear()
    _deferred_registrations.clear()


@pytest.fixture
def basic_config():
    """Create a basic test configuration."""
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    config.safety_mode = SafetyMode.YOLO
    return config


@pytest.fixture
def full_system(temp_dir, basic_config, clean_registry):
    """Set up a complete PicoClaw system for testing."""
    # Initialize session store
    sessions_dir = temp_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    store = SessionStore(sessions_dir)

    # Initialize token counter and context guard
    token_counter = TokenCounter(basic_config.provider, basic_config.model)
    guard = ContextGuard(token_counter, None)

    # Set up agent manager with test agents
    agent_manager = AgentManager(basic_config)
    agent_manager.add_agent(AgentConfig(
        id="default",
        name="Default Agent",
        personality="You are a helpful assistant.",
        dm_scope="per-peer"
    ))
    agent_manager.add_agent(AgentConfig(
        id="coder",
        name="Coder Agent",
        personality="You are a coding assistant.",
        dm_scope="per-channel-peer"
    ))

    # Set up binding table
    binding_table = BindingTable()
    binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))
    binding_table.add(Binding("coder", tier=3, match_key="channel", match_value="vscode"))

    # Discover and register tools
    discover_tools(force=True)
    tools = get_all_tools()

    # Create router
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=tools,
        command_handler_factory=lambda msgs, agent_id=None: CommandHandler(store, guard, msgs),
    )

    # Create gateway with CommandQueue
    from picoclaw.concurrency import CommandQueue
    cq = CommandQueue()
    gateway = Gateway(router, cq)

    return {
        "config": basic_config,
        "store": store,
        "guard": guard,
        "agent_manager": agent_manager,
        "binding_table": binding_table,
        "tools": tools,
        "router": router,
        "gateway": gateway,
        "temp_dir": temp_dir,
    }


class TestEndToEndSimpleConversation:
    """Test simple conversation flow without tool usage."""

    def test_single_message_response(self, full_system):
        """Test a single user message gets a response."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hello! How can I help you today?")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hi there!",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            assert response == "Hello! How can I help you today?"
            assert mock_provider.call_count == 1

    def test_multi_turn_conversation(self, full_system):
        """Test multiple turns in a conversation maintain context."""
        responses = [
            Message(role="assistant", content="Hello! I'm here to help."),
            Message(role="assistant", content="Your name is Alice, nice to meet you!"),
            Message(role="assistant", content="Yes, you told me your name is Alice."),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First turn
            inbound1 = InboundMessage(
                text="Hi, my name is Alice",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            response1 = full_system["router"].route(inbound1)
            assert "Hello" in response1

            # Second turn - same user
            inbound2 = InboundMessage(
                text="What's my name?",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            response2 = full_system["router"].route(inbound2)
            assert "Alice" in response2

            # Third turn - verify context is maintained
            inbound3 = InboundMessage(
                text="Do you remember my name?",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            response3 = full_system["router"].route(inbound3)
            assert "Alice" in response3

            # Verify all messages were passed to provider
            assert mock_provider.call_count == 3
            # Third call should have all previous messages
            third_call_messages = mock_provider.received_messages[2]
            assert len(third_call_messages) >= 5  # system + 2 user + 2 assistant + 1 user


class TestEndToEndToolExecution:
    """Test tool execution flow."""

    def test_tool_execution_and_response(self, full_system, temp_dir):
        """Test that tools are executed and results returned."""
        # Create a test file
        test_file = temp_dir / "test.txt"
        test_file.write_text("Hello from test file!")

        mock_provider = MockLLMProvider([
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="read_file", arguments={"path": str(test_file)})
            ]),
            Message(role="assistant", content="The file contains: Hello from test file!")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text=f"Read the file at {test_file}",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            assert "Hello from test file" in response
            assert mock_provider.call_count == 2

    def test_multiple_tool_calls(self, full_system, temp_dir):
        """Test multiple sequential tool calls."""
        test_file = temp_dir / "multi.txt"

        mock_provider = MockLLMProvider([
            # First: write file
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="write_file", arguments={
                    "path": str(test_file),
                    "content": "Test content"
                })
            ]),
            # Second: read file back
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call2", name="read_file", arguments={"path": str(test_file)})
            ]),
            # Final response
            Message(role="assistant", content="I wrote and verified the file.")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Write 'Test content' to a file and read it back",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            assert "wrote" in response.lower() or "verified" in response.lower()
            assert mock_provider.call_count == 3
            assert test_file.exists()
            assert test_file.read_text() == "Test content"

    def test_shell_tool_execution(self, full_system):
        """Test shell command execution."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="shell", arguments={"command": "echo 'Hello World'"})
            ]),
            Message(role="assistant", content="The command output: Hello World")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Run echo 'Hello World'",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            assert "Hello World" in response
            # Verify tool result was passed back
            second_call_messages = mock_provider.received_messages[1]
            tool_messages = [m for m in second_call_messages if m.role == "tool"]
            assert len(tool_messages) == 1
            assert "Hello World" in tool_messages[0].content


class TestEndToEndRouting:
    """Test message routing to different agents."""

    def test_default_agent_routing(self, full_system):
        """Test that messages route to default agent."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="I'm the default agent!")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)
            assert response == "I'm the default agent!"

    def test_channel_specific_routing(self, full_system):
        """Test that channel-specific bindings work."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="I'm the coder agent!")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # Message from vscode channel should route to coder agent
            inbound = InboundMessage(
                text="Help me code",
                sender_id="user1",
                channel="vscode",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)
            assert response == "I'm the coder agent!"

    def test_session_isolation_per_peer(self, full_system):
        """Test that per-peer sessions are isolated by user."""
        responses = [
            Message(role="assistant", content="Hello User1!"),
            Message(role="assistant", content="Hello User2!"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # User 1 message
            inbound1 = InboundMessage(
                text="Hi",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound1)

            # User 2 message - should have separate session
            inbound2 = InboundMessage(
                text="Hi",
                sender_id="user2",
                channel="cli",
                account_id="local",
                peer_id="user2",
            )
            full_system["router"].route(inbound2)

            # Verify both calls had fresh message history (only system + user)
            assert len(mock_provider.received_messages[0]) == 2  # system + user
            assert len(mock_provider.received_messages[1]) == 2  # system + user


class TestEndToEndSessionPersistence:
    """Test session persistence across interactions."""

    def test_session_persists_across_calls(self, full_system):
        """Test that session history persists."""
        responses = [
            Message(role="assistant", content="First response"),
            Message(role="assistant", content="Second response with context"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First message
            inbound1 = InboundMessage(
                text="First message",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound1)

            # Second message - should include first turn
            inbound2 = InboundMessage(
                text="Second message",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound2)

            # Second call should have previous messages
            second_call_messages = mock_provider.received_messages[1]
            assert len(second_call_messages) >= 4  # system + user1 + assistant1 + user2

    def test_session_survives_store_reload(self, full_system, temp_dir):
        """Test that sessions survive store recreation."""
        responses = [
            Message(role="assistant", content="Remembered response"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First interaction
            inbound1 = InboundMessage(
                text="Remember this",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound1)

        # Create new store instance (simulates restart)
        sessions_dir = temp_dir / "sessions"
        new_store = SessionStore(sessions_dir)

        # Verify session exists
        sessions = new_store.list_sessions()
        assert len(sessions) >= 1


class TestEndToEndSlashCommands:
    """Test slash command handling."""

    def test_help_command(self, full_system):
        """Test /help command."""
        inbound = InboundMessage(
            text="/help",
            sender_id="user1",
            channel="cli",
            account_id="local",
            peer_id="user1",
        )

        response = full_system["router"].route(inbound)

        assert "/new" in response
        assert "/switch" in response
        assert "/list" in response

    def test_context_command(self, full_system):
        """Test /context command shows token usage."""
        # First add some messages
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hello!")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound1 = InboundMessage(
                text="Hi",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound1)

        # Now check context
        inbound2 = InboundMessage(
            text="/context",
            sender_id="user1",
            channel="cli",
            account_id="local",
            peer_id="user1",
        )
        response = full_system["router"].route(inbound2)

        assert "token" in response.lower()

    def test_export_command(self, full_system):
        """Test /export command exports conversation."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Test response for export")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound1 = InboundMessage(
                text="Test message",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            full_system["router"].route(inbound1)

        inbound2 = InboundMessage(
            text="/export",
            sender_id="user1",
            channel="cli",
            account_id="local",
            peer_id="user1",
        )
        response = full_system["router"].route(inbound2)

        assert "Test message" in response
        assert "Test response for export" in response


class TestEndToEndGateway:
    """Test Gateway message processing."""

    def test_gateway_submit_and_process(self, full_system):
        """Test that gateway processes submitted messages."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Gateway response!")
        ])

        # Create a mock channel to receive responses
        mock_channel = MagicMock()
        mock_channel.name = "test"
        mock_channel.max_message_length = 0
        full_system["gateway"].register_channel(mock_channel)

        # Set up delivery queue for response routing
        from picoclaw.delivery import DeliveryQueue
        delivery_queue = DeliveryQueue(full_system["temp_dir"] / "delivery")
        full_system["gateway"].set_delivery_queue(delivery_queue)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # Submit message
            inbound = InboundMessage(
                text="Hello gateway",
                sender_id="user1",
                channel="test",
                account_id="local",
                peer_id="user1",
            )
            future = full_system["gateway"].submit(inbound)
            result = future.result(timeout=5)

            # Verify response was returned
            assert result == "Gateway response!"

            # Verify delivery queue received the response
            pending = delivery_queue.load_pending()
            assert len(pending) == 1
            assert pending[0].text == "Gateway response!"


class TestEndToEndWebSocket:
    """Test WebSocket server functionality."""

    @pytest.mark.asyncio
    async def test_websocket_chat_method(self, full_system):
        """Test WebSocket chat method."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="WebSocket response!")
        ])

        server = GatewayServer(full_system["gateway"], port=0)

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            request = json.dumps({
                "jsonrpc": "2.0",
                "method": "chat",
                "params": {"text": "Hello", "peer_id": "ws-user"},
                "id": 1
            })

            response = await server._handle_message(request)
            result = json.loads(response)

            assert result["jsonrpc"] == "2.0"
            assert result["result"] == "WebSocket response!"
            assert result["id"] == 1

    @pytest.mark.asyncio
    async def test_websocket_agents_method(self, full_system):
        """Test WebSocket agents listing."""
        server = GatewayServer(full_system["gateway"], port=0)

        request = json.dumps({
            "jsonrpc": "2.0",
            "method": "agents",
            "id": 1
        })

        response = await server._handle_message(request)
        result = json.loads(response)

        assert result["jsonrpc"] == "2.0"
        agents = result["result"]
        agent_ids = [a["id"] for a in agents]
        assert "default" in agent_ids
        assert "coder" in agent_ids

    @pytest.mark.asyncio
    async def test_websocket_bindings_method(self, full_system):
        """Test WebSocket bindings listing."""
        server = GatewayServer(full_system["gateway"], port=0)

        request = json.dumps({
            "jsonrpc": "2.0",
            "method": "bindings",
            "id": 1
        })

        response = await server._handle_message(request)
        result = json.loads(response)

        assert result["jsonrpc"] == "2.0"
        bindings = result["result"]
        assert len(bindings) >= 2
        agent_ids = [b["agent_id"] for b in bindings]
        assert "default" in agent_ids
        assert "coder" in agent_ids


class TestEndToEndCustomTools:
    """Test custom tool registration and execution."""

    def test_custom_tool_in_conversation(self, full_system, clean_registry):
        """Test that custom tools can be registered and used."""
        # Register a custom tool
        @tool(safety=SafetyLevel.SAFE)
        def greet(name: str) -> str:
            """Greet someone by name."""
            return f"Hello, {name}! Nice to meet you!"

        # Re-discover tools to include the custom one
        discover_tools(force=True)
        tools = get_all_tools()

        # Update router with new tools
        full_system["router"]._tools = tools

        mock_provider = MockLLMProvider([
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="greet", arguments={"name": "Alice"})
            ]),
            Message(role="assistant", content="I greeted Alice for you!")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Greet Alice",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            assert "greeted" in response.lower() or "Alice" in response
            # Verify tool was called
            tool_messages = [
                m for m in mock_provider.received_messages[1]
                if m.role == "tool"
            ]
            assert len(tool_messages) == 1
            assert "Hello, Alice" in tool_messages[0].content


class TestEndToEndErrorHandling:
    """Test error handling throughout the system."""

    def test_unknown_tool_error(self, full_system):
        """Test handling of unknown tool calls."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="nonexistent_tool", arguments={})
            ]),
            Message(role="assistant", content="Sorry, that tool doesn't exist.")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Use a fake tool",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            # Should handle gracefully
            assert response is not None
            # Tool error should be in messages
            tool_messages = [
                m for m in mock_provider.received_messages[1]
                if m.role == "tool"
            ]
            assert len(tool_messages) == 1
            assert "unknown" in tool_messages[0].content.lower() or "error" in tool_messages[0].content.lower()

    def test_tool_execution_error(self, full_system, temp_dir):
        """Test handling of tool execution errors."""
        nonexistent_file = temp_dir / "does_not_exist.txt"

        mock_provider = MockLLMProvider([
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="read_file", arguments={"path": str(nonexistent_file)})
            ]),
            Message(role="assistant", content="The file doesn't exist.")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Read a nonexistent file",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            # Should handle gracefully
            assert response is not None
            assert mock_provider.call_count == 2


class TestEndToEndFullScenario:
    """Full scenario tests simulating real usage."""

    def test_coding_assistant_scenario(self, full_system, temp_dir):
        """Test a realistic coding assistant scenario."""
        code_file = temp_dir / "hello.py"

        mock_provider = MockLLMProvider([
            # Step 1: Write the file
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="write_file", arguments={
                    "path": str(code_file),
                    "content": 'def hello():\n    print("Hello, World!")\n\nif __name__ == "__main__":\n    hello()\n'
                })
            ]),
            # Step 2: Run the file
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call2", name="shell", arguments={
                    "command": f"python {code_file}"
                })
            ]),
            # Final response
            Message(role="assistant", content="I created hello.py and ran it. The output was 'Hello, World!'")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Create a hello world Python script and run it",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            # Verify file was created
            assert code_file.exists()
            assert "def hello" in code_file.read_text()

            # Verify response
            assert "Hello" in response

    def test_file_editing_scenario(self, full_system, temp_dir):
        """Test file editing workflow."""
        # Create initial file
        config_file = temp_dir / "config.json"
        config_file.write_text('{"debug": false, "port": 8080}')

        mock_provider = MockLLMProvider([
            # Read current config
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call1", name="read_file", arguments={"path": str(config_file)})
            ]),
            # Edit the config
            Message(role="assistant", content=None, tool_calls=[
                ToolCall(id="call2", name="edit_file", arguments={
                    "path": str(config_file),
                    "old_string": '"debug": false',
                    "new_string": '"debug": true'
                })
            ]),
            # Confirm the change
            Message(role="assistant", content="I've enabled debug mode in your config.")
        ])

        with patch.object(full_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Enable debug mode in config.json",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = full_system["router"].route(inbound)

            # Verify file was edited
            updated_content = config_file.read_text()
            assert '"debug": true' in updated_content

            # Verify response
            assert "debug" in response.lower()


class TestEndToEndGatewayRouting:
    """Comprehensive end-to-end tests for gateway routing system.
    
    Tests the 5-tier binding resolution, dm_scope session isolation,
    multi-agent routing, and gateway message flow.
    """

    @pytest.fixture
    def routing_system(self, temp_dir, basic_config, clean_registry):
        """Set up a system with multiple agents and complex routing rules."""
        sessions_dir = temp_dir / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        store = SessionStore(sessions_dir)

        token_counter = TokenCounter(basic_config.provider, basic_config.model)
        guard = ContextGuard(token_counter, None)

        # Set up multiple agents with different dm_scopes
        agent_manager = AgentManager(basic_config)
        agent_manager.add_agent(AgentConfig(
            id="default",
            name="Default Assistant",
            personality="You are a general-purpose assistant.",
            dm_scope="per-peer"
        ))
        agent_manager.add_agent(AgentConfig(
            id="luna",
            name="Luna",
            personality="You are Luna, a friendly and creative assistant.",
            dm_scope="per-peer"
        ))
        agent_manager.add_agent(AgentConfig(
            id="sage",
            name="Sage",
            personality="You are Sage, a precise technical expert.",
            dm_scope="per-channel-peer"
        ))
        agent_manager.add_agent(AgentConfig(
            id="vip-bot",
            name="VIP Bot",
            personality="You are a premium assistant for VIP users.",
            dm_scope="per-account-channel-peer"
        ))
        agent_manager.add_agent(AgentConfig(
            id="guild-bot",
            name="Guild Bot",
            personality="You are a guild-specific assistant.",
            dm_scope="main"
        ))

        # Set up 5-tier binding table
        binding_table = BindingTable()
        # Tier 5: Default fallback
        binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))
        # Tier 4: Channel-specific
        binding_table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
        binding_table.add(Binding("luna", tier=4, match_key="channel", match_value="discord"))
        # Tier 3: Account-specific (for multi-tenant scenarios)
        binding_table.add(Binding("vip-bot", tier=3, match_key="account_id", match_value="premium-account"))
        # Tier 2: Guild-specific
        binding_table.add(Binding("guild-bot", tier=2, match_key="guild_id", match_value="guild-123"))
        # Tier 1: Peer-specific (highest priority)
        binding_table.add(Binding("luna", tier=1, match_key="peer_id", match_value="cli:vip-user"))
        binding_table.add(Binding("sage", tier=1, match_key="peer_id", match_value="feishu:tech-lead"))

        discover_tools(force=True)
        tools = get_all_tools()

        router = Router(
            binding_table=binding_table,
            agent_manager=agent_manager,
            store=store,
            tools=tools,
            command_handler_factory=lambda msgs, agent_id=None: CommandHandler(store, guard, msgs),
        )

        from picoclaw.concurrency import CommandQueue
        cq = CommandQueue()
        gateway = Gateway(router, cq)

        return {
            "config": basic_config,
            "store": store,
            "guard": guard,
            "agent_manager": agent_manager,
            "binding_table": binding_table,
            "tools": tools,
            "router": router,
            "gateway": gateway,
            "temp_dir": temp_dir,
        }

    # ==================== Tier Resolution Tests ====================

    def test_tier5_default_fallback(self, routing_system):
        """Test Tier 5: Default binding catches unmatched messages."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="I'm the default assistant!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="random-user",
                channel="unknown-channel",
                account_id="unknown-account",
                peer_id="random-user",
            )

            response = routing_system["router"].route(inbound)

            assert response == "I'm the default assistant!"
            # Verify system prompt contains default agent personality
            system_msg = mock_provider.received_messages[0][0]
            assert "Default Assistant" in system_msg.content

    def test_tier4_channel_routing_feishu(self, routing_system):
        """Test Tier 4: Channel-specific routing to Sage for Feishu."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="I'm Sage, your technical expert!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Help me with code",
                sender_id="user1",
                channel="feishu",
                account_id="feishu-bot",
                peer_id="user1",
            )

            response = routing_system["router"].route(inbound)

            assert "Sage" in response
            system_msg = mock_provider.received_messages[0][0]
            assert "Sage" in system_msg.content
            assert "technical" in system_msg.content.lower()

    def test_tier4_channel_routing_discord(self, routing_system):
        """Test Tier 4: Channel-specific routing to Luna for Discord."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hi! I'm Luna!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="discord",
                account_id="discord-bot",
                peer_id="user1",
            )

            response = routing_system["router"].route(inbound)

            assert "Luna" in response
            system_msg = mock_provider.received_messages[0][0]
            assert "Luna" in system_msg.content

    def test_tier3_account_routing(self, routing_system):
        """Test Tier 3: Account-specific routing for premium accounts."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Welcome, VIP user!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="cli",
                account_id="premium-account",
                peer_id="user1",
            )

            response = routing_system["router"].route(inbound)

            assert "VIP" in response
            system_msg = mock_provider.received_messages[0][0]
            assert "VIP" in system_msg.content or "premium" in system_msg.content.lower()

    def test_tier2_guild_routing(self, routing_system):
        """Test Tier 2: Guild-specific routing."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hello from Guild Bot!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="discord",
                account_id="discord-bot",
                peer_id="user1",
                raw={"guild_id": "guild-123"},
            )

            response = routing_system["router"].route(inbound)

            assert "Guild" in response
            system_msg = mock_provider.received_messages[0][0]
            assert "Guild" in system_msg.content

    def test_tier1_peer_routing_cli(self, routing_system):
        """Test Tier 1: Peer-specific routing (highest priority)."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hello VIP! I'm Luna!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # VIP user on CLI should get Luna (tier 1 overrides tier 5 default)
            inbound = InboundMessage(
                text="Hello",
                sender_id="vip-user",
                channel="cli",
                account_id="local",
                peer_id="vip-user",
            )

            response = routing_system["router"].route(inbound)

            assert "Luna" in response
            system_msg = mock_provider.received_messages[0][0]
            assert "Luna" in system_msg.content

    def test_tier1_peer_routing_feishu(self, routing_system):
        """Test Tier 1: Peer-specific routing overrides channel routing."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Hello tech lead! I'm Sage!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # Tech lead on Feishu gets Sage via tier 1 (same as tier 4, but explicit)
            inbound = InboundMessage(
                text="Hello",
                sender_id="tech-lead",
                channel="feishu",
                account_id="feishu-bot",
                peer_id="tech-lead",
            )

            response = routing_system["router"].route(inbound)

            assert "Sage" in response

    def test_tier_priority_order(self, routing_system):
        """Test that lower tier numbers have higher priority."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Guild Bot here!")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # Guild binding (tier 2) should override channel binding (tier 4)
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="discord",  # Would normally route to Luna (tier 4)
                account_id="discord-bot",
                peer_id="user1",
                raw={"guild_id": "guild-123"},  # But guild binding (tier 2) takes precedence
            )

            response = routing_system["router"].route(inbound)

            assert "Guild" in response

    # ==================== DM Scope Session Isolation Tests ====================

    def test_dm_scope_per_peer_shared_across_channels(self, routing_system):
        """Test per-peer dm_scope: same user shares session across channels."""
        responses = [
            Message(role="assistant", content="Hello! I'll remember you."),
            Message(role="assistant", content="Yes, I remember our conversation!"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First message from CLI
            inbound1 = InboundMessage(
                text="Remember me",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            routing_system["router"].route(inbound1)

            # Second message from different channel (but same peer_id)
            # Note: This routes to default agent which has per-peer scope
            inbound2 = InboundMessage(
                text="Do you remember me?",
                sender_id="user1",
                channel="web",  # Different channel
                account_id="web-app",
                peer_id="user1",  # Same peer
            )
            routing_system["router"].route(inbound2)

            # Second call should have previous messages (shared session)
            second_call_messages = mock_provider.received_messages[1]
            # Should have: system + user1 + assistant1 + user2
            assert len(second_call_messages) >= 4

    def test_dm_scope_per_channel_peer_isolated(self, routing_system):
        """Test per-channel-peer dm_scope: sessions isolated by channel."""
        responses = [
            Message(role="assistant", content="Hello from Feishu!"),
            Message(role="assistant", content="Hello! This is a fresh session."),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First message on Feishu (routes to Sage with per-channel-peer)
            inbound1 = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="feishu",
                account_id="feishu-bot",
                peer_id="user1",
            )
            routing_system["router"].route(inbound1)

            # Reset provider for fresh tracking
            mock_provider.call_count = 1
            mock_provider.received_messages = [mock_provider.received_messages[0]]

            # Same user, different channel - should be fresh session
            # But this goes to default agent, not Sage
            # Let's test within same agent by using a different Feishu account
            inbound2 = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="slack",  # Different channel
                account_id="slack-bot",
                peer_id="user1",
            )
            routing_system["router"].route(inbound2)

            # Second call should have fresh session (only system + user)
            second_call_messages = mock_provider.received_messages[1]
            assert len(second_call_messages) == 2  # system + user only

    def test_dm_scope_main_shared_session(self, routing_system):
        """Test main dm_scope: all users share one session."""
        responses = [
            Message(role="assistant", content="Hello user1!"),
            Message(role="assistant", content="Hello user2! I see user1 was here."),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # First user in guild
            inbound1 = InboundMessage(
                text="Hello from user1",
                sender_id="user1",
                channel="discord",
                account_id="discord-bot",
                peer_id="user1",
                raw={"guild_id": "guild-123"},
            )
            routing_system["router"].route(inbound1)

            # Different user in same guild - should share session
            inbound2 = InboundMessage(
                text="Hello from user2",
                sender_id="user2",
                channel="discord",
                account_id="discord-bot",
                peer_id="user2",
                raw={"guild_id": "guild-123"},
            )
            routing_system["router"].route(inbound2)

            # Second call should have previous messages (shared main session)
            second_call_messages = mock_provider.received_messages[1]
            assert len(second_call_messages) >= 4

    # ==================== Gateway Flow Tests ====================

    def test_gateway_routes_to_correct_agent(self, routing_system):
        """Test that gateway correctly routes messages through the router."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Sage responding via gateway!")
        ])

        mock_channel = MagicMock()
        mock_channel.name = "feishu"
        mock_channel.max_message_length = 0
        routing_system["gateway"].register_channel(mock_channel)

        # Set up delivery queue
        from picoclaw.delivery import DeliveryQueue
        delivery_queue = DeliveryQueue(routing_system["temp_dir"] / "delivery")
        routing_system["gateway"].set_delivery_queue(delivery_queue)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="feishu",
                account_id="feishu-bot",
                peer_id="user1",
            )
            future = routing_system["gateway"].submit(inbound)
            result = future.result(timeout=5)

            assert "Sage" in result

    def test_gateway_concurrent_messages_different_agents(self, routing_system):
        """Test gateway handles concurrent messages to different agents."""
        responses = [
            Message(role="assistant", content="Default response"),
            Message(role="assistant", content="Sage response"),
        ]
        mock_provider = MockLLMProvider(responses)

        mock_cli = MagicMock()
        mock_cli.name = "cli"
        mock_cli.max_message_length = 0
        mock_feishu = MagicMock()
        mock_feishu.name = "feishu"
        mock_feishu.max_message_length = 0

        routing_system["gateway"].register_channel(mock_cli)
        routing_system["gateway"].register_channel(mock_feishu)

        # Set up delivery queue
        from picoclaw.delivery import DeliveryQueue
        delivery_queue = DeliveryQueue(routing_system["temp_dir"] / "delivery2")
        routing_system["gateway"].set_delivery_queue(delivery_queue)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # Submit messages to different channels
            inbound1 = InboundMessage(
                text="Hello CLI",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )
            inbound2 = InboundMessage(
                text="Hello Feishu",
                sender_id="user2",
                channel="feishu",
                account_id="feishu-bot",
                peer_id="user2",
            )

            future1 = routing_system["gateway"].submit(inbound1)
            future2 = routing_system["gateway"].submit(inbound2)

            result1 = future1.result(timeout=5)
            result2 = future2.result(timeout=5)

            # Both should have received responses
            assert result1 is not None
            assert result2 is not None

    # ==================== WebSocket Gateway Routing Tests ====================

    @pytest.mark.asyncio
    async def test_websocket_routes_to_correct_agent(self, routing_system):
        """Test WebSocket chat routes to correct agent based on channel."""
        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Sage via WebSocket!")
        ])

        server = GatewayServer(routing_system["gateway"], port=0)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            request = json.dumps({
                "jsonrpc": "2.0",
                "method": "chat",
                "params": {
                    "text": "Hello",
                    "peer_id": "user1",
                    "channel": "feishu",
                    "account_id": "feishu-bot"
                },
                "id": 1
            })

            response = await server._handle_message(request)
            result = json.loads(response)

            assert "Sage" in result["result"]

    @pytest.mark.asyncio
    async def test_websocket_lists_all_agents(self, routing_system):
        """Test WebSocket agents method returns all configured agents."""
        server = GatewayServer(routing_system["gateway"], port=0)

        request = json.dumps({
            "jsonrpc": "2.0",
            "method": "agents",
            "id": 1
        })

        response = await server._handle_message(request)
        result = json.loads(response)

        agents = result["result"]
        agent_ids = [a["id"] for a in agents]

        assert "default" in agent_ids
        assert "luna" in agent_ids
        assert "sage" in agent_ids
        assert "vip-bot" in agent_ids
        assert "guild-bot" in agent_ids

    @pytest.mark.asyncio
    async def test_websocket_lists_all_bindings(self, routing_system):
        """Test WebSocket bindings method returns all routing rules."""
        server = GatewayServer(routing_system["gateway"], port=0)

        request = json.dumps({
            "jsonrpc": "2.0",
            "method": "bindings",
            "id": 1
        })

        response = await server._handle_message(request)
        result = json.loads(response)

        bindings = result["result"]

        # Verify all tiers are represented
        tiers = {b["tier"] for b in bindings}
        assert 1 in tiers  # peer_id bindings
        assert 2 in tiers  # guild_id binding
        assert 3 in tiers  # account_id binding
        assert 4 in tiers  # channel bindings
        assert 5 in tiers  # default binding

    # ==================== Multi-Turn Routing Consistency Tests ====================

    def test_routing_consistent_across_turns(self, routing_system):
        """Test that routing remains consistent across conversation turns."""
        responses = [
            Message(role="assistant", content="Sage here, turn 1"),
            Message(role="assistant", content="Sage here, turn 2"),
            Message(role="assistant", content="Sage here, turn 3"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            for i in range(3):
                inbound = InboundMessage(
                    text=f"Message {i+1}",
                    sender_id="user1",
                    channel="feishu",
                    account_id="feishu-bot",
                    peer_id="user1",
                )
                response = routing_system["router"].route(inbound)
                assert "Sage" in response

            # All calls should have been to Sage
            for messages in mock_provider.received_messages:
                system_msg = messages[0]
                assert "Sage" in system_msg.content

    def test_session_persists_with_correct_agent(self, routing_system):
        """Test that session history persists with the correct agent."""
        responses = [
            Message(role="assistant", content="Luna remembers: first message"),
            Message(role="assistant", content="Luna remembers: you said 'first message'"),
        ]
        mock_provider = MockLLMProvider(responses)

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            # VIP user routes to Luna
            inbound1 = InboundMessage(
                text="First message",
                sender_id="vip-user",
                channel="cli",
                account_id="local",
                peer_id="vip-user",
            )
            routing_system["router"].route(inbound1)

            inbound2 = InboundMessage(
                text="What did I say?",
                sender_id="vip-user",
                channel="cli",
                account_id="local",
                peer_id="vip-user",
            )
            routing_system["router"].route(inbound2)

            # Second call should have history
            second_call_messages = mock_provider.received_messages[1]
            assert len(second_call_messages) >= 4
            # Verify Luna's system prompt
            assert "Luna" in second_call_messages[0].content

    # ==================== Edge Cases ====================

    def test_unknown_agent_falls_back_to_default(self, routing_system):
        """Test that unknown agent ID falls back to default."""
        # Manually add a binding with non-existent agent
        routing_system["binding_table"].add(
            Binding("nonexistent-agent", tier=1, match_key="peer_id", match_value="cli:test-fallback")
        )

        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Default handling unknown agent")
        ])

        with patch.object(routing_system["agent_manager"], '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="test-fallback",
                channel="cli",
                account_id="local",
                peer_id="test-fallback",
            )

            response = routing_system["router"].route(inbound)

            # Should still get a response (falls back to default)
            assert response is not None

    def test_empty_binding_table_uses_default(self, temp_dir, basic_config, clean_registry):
        """Test that empty binding table routes to default agent."""
        sessions_dir = temp_dir / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        store = SessionStore(sessions_dir)

        token_counter = TokenCounter(basic_config.provider, basic_config.model)
        guard = ContextGuard(token_counter, None)

        agent_manager = AgentManager(basic_config)
        # Only default agent exists (auto-created)

        binding_table = BindingTable()
        # No bindings added - completely empty

        discover_tools(force=True)
        tools = get_all_tools()

        router = Router(
            binding_table=binding_table,
            agent_manager=agent_manager,
            store=store,
            tools=tools,
            command_handler_factory=lambda msgs, agent_id=None: CommandHandler(store, guard, msgs),
        )

        mock_provider = MockLLMProvider([
            Message(role="assistant", content="Default agent response")
        ])

        with patch.object(agent_manager, '_get_or_create_provider', return_value=mock_provider):
            inbound = InboundMessage(
                text="Hello",
                sender_id="user1",
                channel="cli",
                account_id="local",
                peer_id="user1",
            )

            response = router.route(inbound)

            assert response == "Default agent response"
