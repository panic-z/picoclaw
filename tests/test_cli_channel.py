import pytest
from unittest.mock import MagicMock, patch
from picoclaw.channels.cli import CLIChannel


def test_cli_channel_name():
    channel = CLIChannel()
    assert channel.name == "cli"


def test_cli_channel_send():
    channel = CLIChannel()
    
    # Mock print and stdout
    with patch('builtins.print') as mock_print:
        with patch('sys.stdout.flush'):
            result = channel.send("cli-user", "Hello!")
    
    assert result is True
    mock_print.assert_called_once()
    # Verify it was called with ANSI-colored output
    call_args = mock_print.call_args[0][0]
    assert "Assistant:" in call_args
    assert "Hello!" in call_args


def test_cli_channel_set_gateway():
    channel = CLIChannel()
    mock_gateway = MagicMock()
    channel.set_gateway(mock_gateway)
    assert channel._gateway is mock_gateway


def test_cli_channel_stop():
    channel = CLIChannel()
    channel._running = True
    channel.stop()
    assert channel._running is False
