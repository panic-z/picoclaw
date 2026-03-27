# tests/test_dispatcher.py
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.channels.dispatcher import build_session_key, run_agent_turn
from picoclaw.channels.base import InboundMessage


def test_build_session_key():
    key = build_session_key("feishu", "app123", "chat456")
    assert key == "feishu:app123:chat456"


def test_build_session_key_cli():
    key = build_session_key("cli", "cli-local", "cli-user")
    assert key == "cli:cli-local:cli-user"


def test_run_agent_turn_command_handled(tmp_path):
    from picoclaw.sessions import SessionStore
    from picoclaw.channels.manager import ChannelManager
    from picoclaw.channels.cli import CLIChannel
    
    store = SessionStore(tmp_path)
    manager = ChannelManager()
    mock_channel = MagicMock()
    mock_channel.name = "cli"
    manager.register(mock_channel)
    
    inbound = InboundMessage(
        text="/help",
        sender_id="cli-user",
        channel="cli",
        account_id="cli-local",
        peer_id="cli-user",
    )
    
    def agent_factory():
        return MagicMock()
    
    def command_handler_factory(messages):
        handler = MagicMock()
        handler.parse.return_value = MagicMock(handled=True, output="Help text")
        return handler
    
    run_agent_turn(inbound, manager, store, agent_factory, command_handler_factory)
    
    mock_channel.send.assert_called_once_with("cli-user", "Help text")
