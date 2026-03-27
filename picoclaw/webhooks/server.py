# picoclaw/webhooks/server.py
from __future__ import annotations

import hmac
import logging
import threading
from typing import TYPE_CHECKING, Any

from picoclaw.channels.base import InboundMessage
from picoclaw.events import Event, Priority

if TYPE_CHECKING:
    from picoclaw.events import EventBus
    from picoclaw.gateway.server import Gateway

log = logging.getLogger(__name__)


def _parse_priority(value: Any) -> Priority:
    """Parse a priority string, defaulting to NORMAL."""
    if not value:
        return Priority.NORMAL
    try:
        return Priority[str(value).upper()]
    except KeyError:
        return Priority.NORMAL


class WebhookServer:
    """Lightweight HTTP server for /hooks/wake and /hooks/agent endpoints."""

    def __init__(
        self,
        event_bus: "EventBus",
        gateway: "Gateway",
        secret: str | None = None,
        host: str = "127.0.0.1",
        port: int = 18790,
    ) -> None:
        self._event_bus = event_bus
        self._gateway = gateway
        self._secret = secret
        self._host = host
        self._port = port
        self._thread: threading.Thread | None = None
        self._app = None
        self._runner = None
        self._loop = None

    def _check_auth(self, auth_header: str | None) -> bool:
        """Validate Bearer token. If no secret configured, allow all."""
        if self._secret:
            if not auth_header:
                return False
            return hmac.compare_digest(auth_header, f"Bearer {self._secret}")
        return True

    def _handle_wake(self, body: dict) -> None:
        """Process a /hooks/wake request — publish event to EventBus."""
        if "type" not in body:
            raise ValueError("Missing required field: type")

        event = Event(
            type=body["type"],
            source="webhook",
            payload=body.get("payload", {}),
            priority=_parse_priority(body.get("priority")),
        )
        self._event_bus.publish(event)
        log.info("Webhook wake: published event %s (priority=%s)", event.type, event.priority.name)

    def _handle_agent(self, body: dict) -> str:
        """Process a /hooks/agent request — trigger an agent turn."""
        if "prompt" not in body:
            raise ValueError("Missing required field: prompt")

        message = InboundMessage(
            text=body["prompt"],
            sender_id="webhook",
            channel="webhook",
            peer_id="webhook",
            raw={"source": "webhook", "session": body.get("session", "isolated")},
        )
        response = self._gateway._router.route(message)
        log.info("Webhook agent: routed prompt, got %d char response", len(response or ""))
        return response

    def start(self) -> None:
        """Start the webhook HTTP server in a background thread."""
        try:
            from aiohttp import web
        except ImportError:
            log.warning("aiohttp not installed — webhook server disabled. Install with: pip install aiohttp")
            return

        import asyncio

        app = web.Application()
        app.router.add_post("/hooks/wake", self._aio_wake)
        app.router.add_post("/hooks/agent", self._aio_agent)
        self._app = app

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            runner = web.AppRunner(app)
            loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, self._host, self._port)
            loop.run_until_complete(site.start())
            self._loop = loop
            self._runner = runner
            log.info("Webhook server listening on %s:%d", self._host, self._port)
            loop.run_forever()

        self._thread = threading.Thread(target=run, daemon=True, name="webhook-server")
        self._thread.start()

    def stop(self) -> None:
        """Stop the webhook server."""
        import asyncio

        if self._loop and self._runner:
            loop = self._loop
            runner = self._runner

            async def _shutdown():
                await runner.cleanup()
                loop.call_soon_threadsafe(loop.stop)

            self._loop.call_soon_threadsafe(
                lambda: asyncio.ensure_future(_shutdown())
            )
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        self._thread = None
        self._loop = None
        self._runner = None

    async def _aio_wake(self, request):
        from aiohttp import web

        if not self._check_auth(request.headers.get("Authorization")):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            body = await request.json()
            self._handle_wake(body)
            return web.json_response({"status": "ok"})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            log.exception("Error in /hooks/wake")
            return web.json_response({"error": "internal"}, status=500)

    async def _aio_agent(self, request):
        from aiohttp import web

        if not self._check_auth(request.headers.get("Authorization")):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            body = await request.json()
            response = self._handle_agent(body)
            return web.json_response({"status": "ok", "response": response})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            log.exception("Error in /hooks/agent")
            return web.json_response({"error": "internal"}, status=500)
