"""Discord channel using Discord REST API (HTTP-only, send-only mode).

Receiving messages is not implemented in this adapter — Discord requires either
a persistent WebSocket gateway connection or registered slash-command/webhook
endpoints to deliver inbound messages.

TODO: Implement full Discord gateway WebSocket receive loop (opcode HELLO /
      heartbeat / IDENTIFY / DISPATCH MESSAGE_CREATE) for bidirectional use.
"""
import logging
from typing import TYPE_CHECKING

import httpx

from picoclaw.channels.base import Channel, InboundMessage

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway

logger = logging.getLogger(__name__)


class DiscordChannel(Channel):
    """
    Discord channel using Discord REST API.

    Send-only: receive() always returns None.
    Inbound delivery can be wired up via Discord webhook integration (future work).

    Required constructor args:
    - bot_token: str  (Discord Bot token, *without* the ``Bot `` prefix —
                       the adapter prepends it automatically)
    - default_channel_id: str | None  (used when send() is called with empty ``to``)
    """

    name = "discord"
    max_message_length = 2000

    BASE_URL = "https://discord.com/api/v10"

    def __init__(
        self,
        bot_token: str,
        default_channel_id: str | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.default_channel_id = default_channel_id
        self._gateway: "Gateway | None" = None

    # ------------------------------------------------------------------
    # Channel lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Validate configuration. No background threads needed for HTTP-only mode."""
        if not self.bot_token:
            raise ValueError(
                "DiscordChannel requires a bot_token. "
                "Set it via the constructor or the DISCORD_BOT_TOKEN environment variable."
            )
        logger.info("DiscordChannel ready (HTTP-only / send-only mode)")

    def stop(self) -> None:
        """No-op for HTTP-only mode."""

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------

    def receive(self) -> InboundMessage | None:
        """Returns None — inbound receive is not implemented in HTTP-only mode."""
        return None

    def send(self, to: str, text: str, **kwargs) -> bool:
        """
        POST a message to Discord channel ``to`` (falls back to default_channel_id).
        Returns True on success (HTTP 200), False otherwise.
        """
        channel_id = to or self.default_channel_id
        if not channel_id:
            logger.error("DiscordChannel.send: no channel_id provided and no default_channel_id set")
            return False

        url = f"{self.BASE_URL}/channels/{channel_id}/messages"
        headers = {"Authorization": f"Bot {self.bot_token}"}

        try:
            resp = httpx.post(url, headers=headers, json={"content": text}, timeout=10.0)
            if resp.status_code in (200, 204):
                return True
            try:
                body = resp.json()
            except Exception:
                body = resp.text
            logger.warning("Discord send failed (%s): %s", resp.status_code, body)
            return False
        except Exception as exc:
            logger.error("DiscordChannel.send error: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Gateway integration
    # ------------------------------------------------------------------

    def set_gateway(self, gateway: "Gateway") -> None:
        """Set the gateway this channel connects through."""
        self._gateway = gateway
