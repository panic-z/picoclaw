# tests/test_channel_integration.py
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.channels import (
    CLIChannel, ChannelManager, InboundMessage,
    build_session_key, run_agent_turn,
)
from picoclaw.sessions import SessionStore


def test_full_cli_flow(tmp_path):
    """Test complete flow: message -> agent -> response."""
    store = SessionStore(tmp_path)
    manager = ChannelManager()
    
    mock_channel = MagicMock()
    mock_channel.name = "cli"
    manager.register(mock_channel)
    
    inbound = InboundMessage(
        text="Hello",
        sender_id="cli-user",
        channel="cli",
        account_id="cli-local",
        peer_id="cli-user",
    )
    
    mock_agent = MagicMock()
    mock_agent.run.return_value = "Hi there!"
    mock_agent.messages = []
    
    def agent_factory():
        return mock_agent
    
    def command_handler_factory(messages):
        handler = MagicMock()
        handler.parse.return_value = MagicMock(handled=False)
        return handler
    
    run_agent_turn(inbound, manager, store, agent_factory, command_handler_factory)
    
    mock_agent.run.assert_called_once_with("Hello")
    mock_channel.send.assert_called_once_with("cli-user", "Hi there!")


def test_peer_scoped_sessions(tmp_path):
    """Test that different peers get different sessions."""
    store = SessionStore(tmp_path)
    
    key1 = build_session_key("feishu", "app1", "user1")
    key2 = build_session_key("feishu", "app1", "user2")
    
    session1 = store.get_or_create_session(key1)
    session2 = store.get_or_create_session(key2)
    
    assert session1 != session2
    
    # Same peer gets same session
    session1_again = store.get_or_create_session(key1)
    assert session1 == session1_again
