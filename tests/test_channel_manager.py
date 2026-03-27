import pytest
import time
from unittest.mock import MagicMock
from picoclaw.channels.manager import ChannelManager
from picoclaw.channels.base import Channel, InboundMessage


class MockChannel(Channel):
    name = "mock"
    
    def __init__(self):
        self._messages = []
        self._running = True
    
    def receive(self) -> InboundMessage | None:
        if not self._running or not self._messages:
            time.sleep(0.1)
            return None
        return self._messages.pop(0)
    
    def send(self, to: str, text: str, **kwargs) -> bool:
        return True
    
    def stop(self) -> None:
        self._running = False
    
    def push(self, msg: InboundMessage) -> None:
        self._messages.append(msg)


def test_manager_register():
    manager = ChannelManager()
    channel = MockChannel()
    manager.register(channel)
    assert manager.get("mock") is channel


def test_manager_get_unknown_returns_none():
    manager = ChannelManager()
    assert manager.get("unknown") is None


def test_manager_start_stop():
    manager = ChannelManager()
    channel = MockChannel()
    manager.register(channel)
    manager.start_all()
    assert manager._running is True
    manager.stop_all()
    assert manager._running is False


def test_manager_receive_from_queue():
    manager = ChannelManager()
    channel = MockChannel()
    manager.register(channel)
    
    msg = InboundMessage(text="test", sender_id="user1", channel="mock")
    channel.push(msg)
    
    manager.start_all()
    time.sleep(0.2)
    
    received = manager.receive()
    manager.stop_all()
    
    assert received is not None
    assert received.text == "test"
