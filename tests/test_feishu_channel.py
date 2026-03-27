import pytest
import time
from unittest.mock import MagicMock, patch
from picoclaw.channels.feishu import FeishuChannel


def test_feishu_channel_name():
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    assert channel.name == "feishu"


def test_feishu_handle_challenge():
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    result = channel._handle_webhook({"challenge": "test123"})
    assert result == {"challenge": "test123"}


def test_feishu_handle_text_message():
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    mock_gateway = MagicMock()
    channel.set_gateway(mock_gateway)
    
    data = {
        "event": {
            "message": {
                "message_id": "msg1",
                "chat_id": "chat123",
                "chat_type": "p2p",
                "content": '{"text": "hello"}',
                "message_type": "text",
            },
            "sender": {
                "sender_id": {"open_id": "user456"},
            },
        },
    }
    result = channel._handle_webhook(data)
    assert result == {"code": 0}
    
    # Verify message was submitted to gateway
    mock_gateway.submit.assert_called_once()
    msg = mock_gateway.submit.call_args[0][0]
    assert msg.text == "hello"
    assert msg.sender_id == "user456"
    assert msg.peer_id == "chat123"


def test_feishu_handle_group_message():
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    mock_gateway = MagicMock()
    channel.set_gateway(mock_gateway)
    
    data = {
        "event": {
            "message": {
                "message_id": "msg1",
                "chat_id": "group789",
                "chat_type": "group",
                "content": '{"text": "@bot hi"}',
                "message_type": "text",
            },
            "sender": {
                "sender_id": {"open_id": "user456"},
            },
        },
    }
    result = channel._handle_webhook(data)
    
    msg = mock_gateway.submit.call_args[0][0]
    assert msg.is_group is True
    assert msg.peer_id == "group789"


def test_feishu_handle_message_no_gateway():
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    # No gateway set
    
    data = {
        "event": {
            "message": {
                "message_id": "msg1",
                "chat_id": "chat123",
                "chat_type": "p2p",
                "content": '{"text": "hello"}',
                "message_type": "text",
            },
            "sender": {
                "sender_id": {"open_id": "user456"},
            },
        },
    }
    # Should not raise, just log warning
    result = channel._handle_webhook(data)
    assert result == {"code": 0}


@patch("picoclaw.channels.feishu.httpx")
def test_feishu_ensure_token(mock_httpx):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "tenant_access_token": "token123",
        "expire": 7200,
    }
    mock_httpx.post.return_value = mock_response
    
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    channel._ensure_token()
    
    assert channel._access_token == "token123"
    mock_httpx.post.assert_called_once()


@patch("picoclaw.channels.feishu.httpx")
def test_feishu_send(mock_httpx):
    mock_response = MagicMock()
    mock_response.json.return_value = {"code": 0}
    mock_httpx.post.return_value = mock_response
    
    channel = FeishuChannel(app_id="app1", app_secret="secret1")
    channel._access_token = "token123"
    channel._token_expires = time.time() + 3600
    
    result = channel.send("chat123", "Hello!")
    
    assert result is True
