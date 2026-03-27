# tests/test_gateway_concurrency.py
import pytest
from unittest.mock import MagicMock
from concurrent.futures import Future
from picoclaw.gateway import Gateway
from picoclaw.concurrency import CommandQueue
from picoclaw.channels.base import InboundMessage


def test_gateway_submit_returns_future():
    router = MagicMock()
    router.route.return_value = "response"
    cq = CommandQueue()
    gateway = Gateway(router, cq)

    msg = InboundMessage(
        text="hello",
        sender_id="user",
        channel="cli",
        account_id="acc",
        peer_id="peer",
        raw={},
    )
    future = gateway.submit(msg)

    assert isinstance(future, Future)
    assert future.result(timeout=2) == "response"


def test_gateway_backward_compatible_without_command_queue():
    router = MagicMock()
    router.route.return_value = "response"
    gateway = Gateway(router)  # No CommandQueue

    msg = InboundMessage(
        text="hello",
        sender_id="user",
        channel="cli",
        account_id="acc",
        peer_id="peer",
        raw={},
    )
    future = gateway.submit(msg)

    assert isinstance(future, Future)
    assert future.result(timeout=2) == "response"


def test_gateway_routes_to_main_lane():
    router = MagicMock()
    router.route.return_value = "response"
    cq = CommandQueue()
    gateway = Gateway(router, cq)

    msg = InboundMessage(
        text="hello",
        sender_id="user",
        channel="cli",
        account_id="acc",
        peer_id="peer",
        raw={},
    )
    gateway.submit(msg).result(timeout=2)

    # Verify main lane was used
    assert "main" in cq._lanes
