import time
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from picoclaw.delivery import DeliveryQueue, DeliveryRunner
from picoclaw.gateway.server import Gateway
from picoclaw.channels.base import InboundMessage


def test_gateway_enqueues_response(tmp_path):
    from picoclaw.concurrency import CommandQueue
    
    router = MagicMock()
    router.route.return_value = "Hello response"
    cq = CommandQueue()
    gateway = Gateway(router, cq)

    queue = DeliveryQueue(tmp_path / "delivery")
    gateway.set_delivery_queue(queue)

    channel = MagicMock()
    channel.name = "cli"
    channel.max_message_length = 0
    gateway.register_channel(channel)

    msg = InboundMessage(text="Hi", sender_id="u1", channel="cli", peer_id="u1")
    future = gateway.submit(msg)
    future.result(timeout=2)  # Wait for processing

    pending = queue.load_pending()
    assert len(pending) == 1
    assert pending[0].text == "Hello response"
