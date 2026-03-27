"""Tests for TelegramChannel and DiscordChannel adapters."""
from unittest.mock import MagicMock, patch

import pytest

from picoclaw.channels.base import InboundMessage
from picoclaw.channels.telegram import TelegramChannel
from picoclaw.channels.discord import DiscordChannel


# ---------------------------------------------------------------------------
# TelegramChannel tests
# ---------------------------------------------------------------------------

def _make_telegram(**kwargs) -> TelegramChannel:
    defaults = {"bot_token": "123:ABC"}
    defaults.update(kwargs)
    return TelegramChannel(**defaults)


def test_telegram_name():
    ch = _make_telegram()
    assert ch.name == "telegram"


@patch("picoclaw.channels.telegram.httpx")
def test_telegram_send_success(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 1}}
    mock_httpx.post.return_value = mock_resp

    ch = _make_telegram()
    result = ch.send("chat42", "hello")

    assert result is True
    mock_httpx.post.assert_called_once()


@patch("picoclaw.channels.telegram.httpx")
def test_telegram_send_failure(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.json.return_value = {"ok": False, "description": "Bad Request"}
    mock_httpx.post.return_value = mock_resp

    ch = _make_telegram()
    result = ch.send("chat42", "hello")

    assert result is False


@patch("picoclaw.channels.telegram.httpx")
def test_telegram_default_chat_id(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {}}
    mock_httpx.post.return_value = mock_resp

    ch = _make_telegram(default_chat_id="default99")
    result = ch.send("", "hello default")

    assert result is True
    call_kwargs = mock_httpx.post.call_args
    payload = call_kwargs[1].get("json") or call_kwargs[0][1]
    assert payload["chat_id"] == "default99"


def test_telegram_receive_from_queue():
    ch = _make_telegram()
    msg = InboundMessage(text="queued", sender_id="u1", channel="telegram")
    ch._queue.put(msg)

    received = ch.receive()
    assert received is not None
    assert received.text == "queued"


def test_telegram_process_update():
    ch = _make_telegram()
    update = {
        "update_id": 101,
        "message": {
            "message_id": 5,
            "from": {"id": 999, "username": "alice"},
            "chat": {"id": 42, "type": "private"},
            "text": "Hello bot!",
        },
    }
    ch._process_update(update)

    msg = ch._queue.get_nowait()
    assert msg.text == "Hello bot!"
    assert msg.sender_id == "999"
    assert msg.peer_id == "42"
    assert msg.channel == "telegram"
    assert msg.is_group is False


def test_telegram_process_update_group():
    ch = _make_telegram()
    update = {
        "update_id": 202,
        "message": {
            "message_id": 6,
            "from": {"id": 777, "username": "bob"},
            "chat": {"id": -100, "type": "group"},
            "text": "group msg",
        },
    }
    ch._process_update(update)
    msg = ch._queue.get_nowait()
    assert msg.is_group is True
    assert msg.peer_id == "-100"


# ---------------------------------------------------------------------------
# DiscordChannel tests
# ---------------------------------------------------------------------------

def _make_discord(**kwargs) -> DiscordChannel:
    defaults = {"bot_token": "Bot xyz.abc"}
    defaults.update(kwargs)
    return DiscordChannel(**defaults)


def test_discord_name():
    ch = _make_discord()
    assert ch.name == "discord"


@patch("picoclaw.channels.discord.httpx")
def test_discord_send_success(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "111"}
    mock_httpx.post.return_value = mock_resp

    ch = _make_discord()
    result = ch.send("chan123", "hello discord")

    assert result is True
    mock_httpx.post.assert_called_once()


@patch("picoclaw.channels.discord.httpx")
def test_discord_send_failure(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 403
    mock_resp.json.return_value = {"message": "Missing Permissions"}
    mock_httpx.post.return_value = mock_resp

    ch = _make_discord()
    result = ch.send("chan123", "hi")

    assert result is False


@patch("picoclaw.channels.discord.httpx")
def test_discord_default_channel(mock_httpx):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "222"}
    mock_httpx.post.return_value = mock_resp

    ch = _make_discord(default_channel_id="default_chan")
    result = ch.send("", "hello default")

    assert result is True
    call_kwargs = mock_httpx.post.call_args
    url = call_kwargs[0][0] if call_kwargs[0] else call_kwargs[1].get("url", "")
    assert "default_chan" in url


def test_discord_receive_none():
    ch = _make_discord()
    assert ch.receive() is None


def test_discord_no_token_raises():
    ch = DiscordChannel(bot_token="")
    with pytest.raises(ValueError):
        ch.start()
