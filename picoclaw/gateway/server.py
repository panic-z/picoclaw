import json
import logging
import asyncio
from concurrent.futures import Future
from typing import TYPE_CHECKING

import websockets

from picoclaw.channels.base import Channel, InboundMessage
from picoclaw.delivery import chunk_message

if TYPE_CHECKING:
    from picoclaw.routing.router import Router
    from picoclaw.concurrency import CommandQueue

logger = logging.getLogger(__name__)


class Gateway:
    """Central hub that all channels connect through.
    
    Architecture:
        Channel ──► Gateway.submit() ──► CommandQueue ──► Router ──► Channel.send()
    """

    def __init__(self, router: "Router", command_queue: "CommandQueue" = None):
        self._router = router
        self._command_queue = command_queue
        self._channels: dict[str, Channel] = {}
        self._delivery_queue = None
        self._output_channel: str = "cli"

    def set_delivery_queue(self, queue) -> None:
        self._delivery_queue = queue

    def set_output_channel(self, channel: str) -> None:
        self._output_channel = channel

    def register_channel(self, channel: Channel) -> None:
        """Register a channel with the gateway."""
        self._channels[channel.name] = channel

    def get_channel(self, name: str) -> Channel | None:
        """Get a registered channel by name."""
        return self._channels.get(name)

    def submit(self, message: InboundMessage) -> Future:
        """Submit a message for processing. Returns a Future with the response."""
        from picoclaw.concurrency import LANE_MAIN
        from picoclaw.concurrency.queue import LANE_ANNOUNCE

        if not self._command_queue:
            result = self._router.route(message)
            future = Future()
            future.set_result(result)
            return future

        # Announce messages (child→parent delegation results) run on a dedicated lane
        # so they never block LANE_MAIN while the parent agent processes the result.
        lane = LANE_ANNOUNCE if message.target_session_key else LANE_MAIN

        def do_route():
            response = self._router.route(message)
            channel, peer_id = self._resolve_output(message)
            if channel and self._delivery_queue and response:
                for chunk in chunk_message(response, channel.max_message_length):
                    self._delivery_queue.enqueue(channel.name, peer_id, chunk)
            return response

        return self._command_queue.enqueue(lane, do_route)

    def _resolve_output(self, message: InboundMessage) -> tuple:
        if message.channel in ("heartbeat", "cron", "internal"):
            channel = self._channels.get(self._output_channel)
            return channel, "system"
        channel = self._channels.get(message.channel)
        return channel, message.peer_id


class GatewayServer:
    """WebSocket server that connects to the Gateway."""

    def __init__(
        self,
        gateway: Gateway,
        host: str = "127.0.0.1",
        port: int = 8765,
    ):
        self._gateway = gateway
        self._host = host
        self._port = port
        self._server = None

    async def start(self) -> None:
        self._server = await websockets.serve(
            self._handle_connection, self._host, self._port
        )
        logger.info(f"WebSocket server started on ws://{self._host}:{self._port}")

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_connection(self, websocket):
        try:
            async for message in websocket:
                try:
                    response = await self._handle_message(message)
                    await websocket.send(response)
                except Exception as exc:
                    logger.exception("Error handling message: %s", exc)
                    try:
                        await websocket.send(self._error_response(-32603, str(exc), None))
                    except Exception:
                        pass
        except (websockets.exceptions.ConnectionClosedOK, websockets.exceptions.ConnectionClosedError):
            logger.debug("WebSocket client disconnected")
        except Exception as exc:
            logger.exception("Unexpected error in WebSocket handler: %s", exc)

    async def _handle_message(self, raw: str) -> str:
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            return self._error_response(-32700, "Parse error", None)

        req_id = req.get("id")
        method = req.get("method")

        if method == "chat":
            return await self._handle_chat(req, req_id)
        elif method == "agents":
            return await self._handle_agents(req_id)
        elif method == "bindings":
            return await self._handle_bindings(req_id)
        else:
            return self._error_response(-32601, f"Method not found: {method}", req_id)

    async def _handle_chat(self, req: dict, req_id) -> str:
        params = req.get("params", {})
        inbound = InboundMessage(
            text=params.get("text", ""),
            sender_id=params.get("peer_id", "anonymous"),
            channel=params.get("channel", "gateway"),
            account_id=params.get("account_id", "gateway"),
            peer_id=params.get("peer_id", "anonymous"),
        )

        loop = asyncio.get_running_loop()
        future = await loop.run_in_executor(
            None, self._gateway.submit, inbound
        )
        try:
            result = future.result(timeout=300)
        except TimeoutError:
            return self._error_response(-32603, "Request timed out", req_id)
        except Exception as exc:
            return self._error_response(-32603, str(exc), req_id)

        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    async def _handle_agents(self, req_id) -> str:
        agents = self._gateway._router.get_agents()
        result = [{"id": a.id, "name": a.name} for a in agents]
        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    async def _handle_bindings(self, req_id) -> str:
        bindings = self._gateway._router.get_bindings()
        result = [
            {"agent_id": b.agent_id, "tier": b.tier, "match_key": b.match_key, "match_value": b.match_value}
            for b in bindings
        ]
        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    def _error_response(self, code: int, message: str, req_id) -> str:
        return json.dumps({
            "jsonrpc": "2.0",
            "error": {"code": code, "message": message},
            "id": req_id
        })
