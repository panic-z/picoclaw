import pytest
from picoclaw.channels.base import Media, InboundMessage


def test_media_creation():
    media = Media(type="image", url="https://example.com/img.png")
    assert media.type == "image"
    assert media.url == "https://example.com/img.png"
    assert media.name == ""
    assert media.mime_type == ""


def test_inbound_message_minimal():
    msg = InboundMessage(text="hello", sender_id="user1")
    assert msg.text == "hello"
    assert msg.sender_id == "user1"
    assert msg.channel == ""
    assert msg.media == []


def test_inbound_message_full():
    media = Media(type="file", url="/path/to/file.pdf", name="doc.pdf")
    msg = InboundMessage(
        text="check this",
        sender_id="user1",
        channel="feishu",
        account_id="app123",
        peer_id="chat456",
        is_group=True,
        media=[media],
        raw={"event_id": "ev1"},
    )
    assert msg.is_group is True
    assert len(msg.media) == 1
    assert msg.raw["event_id"] == "ev1"


def test_inbound_message_target_session_key_default():
    msg = InboundMessage(text="hello", sender_id="user1")
    assert msg.target_session_key is None


def test_inbound_message_target_session_key_set():
    msg = InboundMessage(
        text="hello", sender_id="user1",
        target_session_key="agent:luna:direct:user1",
    )
    assert msg.target_session_key == "agent:luna:direct:user1"
