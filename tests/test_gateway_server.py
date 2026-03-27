import pytest
import json
import asyncio
from unittest.mock import MagicMock, AsyncMock, patch

pytest_plugins = ('pytest_asyncio',)

from picoclaw.gateway.server import Gateway, GatewayServer


@pytest.fixture
def mock_router():
    router = MagicMock()
    router.route.return_value = "Hello from agent!"
    router.get_agents.return_value = []
    router.get_bindings.return_value = []
    return router


@pytest.fixture
def mock_gateway(mock_router):
    gateway = Gateway(mock_router)
    return gateway


def test_gateway_init(mock_router):
    gateway = Gateway(mock_router)
    assert gateway._router is mock_router
    assert len(gateway._channels) == 0


def test_gateway_register_channel(mock_router):
    gateway = Gateway(mock_router)
    mock_channel = MagicMock()
    mock_channel.name = "test"
    gateway.register_channel(mock_channel)
    assert gateway.get_channel("test") is mock_channel


def test_gateway_submit(mock_router):
    gateway = Gateway(mock_router)
    mock_message = MagicMock()
    future = gateway.submit(mock_message)
    # Without CommandQueue, submit returns a completed Future
    from concurrent.futures import Future
    assert isinstance(future, Future)
    assert future.result(timeout=1) == "Hello from agent!"


def test_gateway_server_init(mock_gateway):
    server = GatewayServer(mock_gateway, host="localhost", port=8765)
    assert server._host == "localhost"
    assert server._port == 8765


@pytest.mark.asyncio
async def test_gateway_server_handle_chat_message(mock_gateway):
    server = GatewayServer(mock_gateway)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "chat",
        "params": {"text": "hello", "peer_id": "user1"},
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert result["jsonrpc"] == "2.0"
    assert result["result"] == "Hello from agent!"
    assert result["id"] == 1


@pytest.mark.asyncio
async def test_gateway_server_handle_invalid_json(mock_gateway):
    server = GatewayServer(mock_gateway)
    
    response = await server._handle_message("not json")
    result = json.loads(response)
    
    assert "error" in result
    assert result["error"]["code"] == -32700  # Parse error


@pytest.mark.asyncio
async def test_gateway_server_handle_unknown_method(mock_gateway):
    server = GatewayServer(mock_gateway)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "unknown",
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert "error" in result
    assert result["error"]["code"] == -32601  # Method not found


@pytest.mark.asyncio
async def test_gateway_server_handle_agents(mock_gateway):
    server = GatewayServer(mock_gateway)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "agents",
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert result["jsonrpc"] == "2.0"
    assert result["result"] == []
    assert result["id"] == 1


@pytest.mark.asyncio
async def test_gateway_server_handle_bindings(mock_gateway):
    server = GatewayServer(mock_gateway)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "bindings",
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert result["jsonrpc"] == "2.0"
    assert result["result"] == []
    assert result["id"] == 1
