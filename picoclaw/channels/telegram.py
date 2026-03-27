"""Telegram bot channel using Telegram Bot API (long polling)."""
import logging
import queue
import threading
import time
from typing import TYPE_CHECKING

import httpx

from picoclaw.channels.base import Channel, InboundMessage

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway

logger = logging.getLogger(__name__)


class TelegramChannel(Channel):
    """
    Telegram bot channel using Telegram Bot API (long polling mode).

    Required constructor args:
    - bot_token: str  (from @BotFather)
    - default_chat_id: str | None  (used when send() is called with empty ``to``)
    - poll_interval: float = 2.0  (seconds between polling batches on error)
    """

    name = "telegram"
    max_message_length = 4096

    BASE_URL = "https://api.telegram.org/bot{token}"

    def __init__(
        self,
        bot_token: str,
        default_chat_id: str | None = None,
        poll_interval: float = 2.0,
    ) -> None:
        self.bot_token = bot_token
        self.default_chat_id = default_chat_id
        self.poll_interval = poll_interval

        self._base_url = self.BASE_URL.format(token=bot_token)
        self._queue: queue.Queue[InboundMessage] = queue.Queue()
        self._offset: int = 0
        self._running = False
        self._thread: threading.Thread | None = None
        self._gateway: "Gateway | None" = None

    # ------------------------------------------------------------------
    # Channel lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start long-polling loop in a background daemon thread."""
        if self._running:
            return
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="telegram-poll")
        self._thread.start()
        self._running = True
        logger.info("TelegramChannel started (long-polling)")

    def stop(self) -> None:
        """Signal the polling loop to stop."""
        self._running = False
        logger.info("TelegramChannel stopped")

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------

    def receive(self) -> InboundMessage | None:
        """Block until a message arrives (timeout 5 s). Returns None on shutdown."""
        while self._running or not self._queue.empty():
            try:
                return self._queue.get(timeout=5)
            except queue.Empty:
                if not self._running:
                    return None
        return None

    def send(self, to: str, text: str, **kwargs) -> bool:
        """
        Send a text message to ``to`` (falls back to default_chat_id if empty).
        Pass ``markdown=True`` in kwargs to use MarkdownV2 parse mode.
        """
        chat_id = to or self.default_chat_id
        if not chat_id:
            logger.error("TelegramChannel.send: no chat_id provided and no default_chat_id set")
            return False

        payload: dict = {"chat_id": chat_id, "text": text}
        if kwargs.get("markdown"):
            payload["parse_mode"] = "MarkdownV2"

        try:
            resp = httpx.post(f"{self._base_url}/sendMessage", json=payload, timeout=10.0)
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                return True
            logger.warning("Telegram sendMessage failed: %s", data)
            return False
        except Exception as exc:
            logger.error("TelegramChannel.send error: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _poll_loop(self) -> None:
        """Long-polling loop. Calls getUpdates with timeout=30."""
        _error_count = 0
        while self._running:
            try:
                resp = httpx.get(
                    f"{self._base_url}/getUpdates",
                    params={"offset": self._offset, "timeout": 30},
                    timeout=35.0,
                )
                if resp.status_code == 429:
                    retry_after = resp.json().get("parameters", {}).get("retry_after", 30)
                    logger.warning("Telegram rate limited, sleeping %ds", retry_after)
                    time.sleep(retry_after)
                    continue
                if not resp.ok:
                    logger.warning("Telegram poll failed: %d", resp.status_code)
                    _error_count += 1
                    time.sleep(min(2 ** _error_count, 300))
                    continue
                data = resp.json()
                if not data.get("ok"):
                    logger.warning("getUpdates returned not-ok: %s", data)
                    _error_count += 1
                    time.sleep(min(2 ** _error_count, 300))
                    continue
                _error_count = 0
                for update in data.get("result", []):
                    self._process_update(update)
                    self._offset = update["update_id"] + 1
            except Exception as exc:
                if self._running:
                    _error_count += 1
                    wait = min(2 ** _error_count, 300)
                    logger.warning("Telegram poll error (retry in %ds): %s", wait, exc)
                    time.sleep(wait)

    def _process_update(self, update: dict) -> None:
        """Parse a Telegram update dict into an InboundMessage and enqueue it."""
        msg = update.get("message") or update.get("edited_message")
        if not msg:
            return

        sender = msg.get("from", {})
        chat = msg.get("chat", {})
        chat_type = chat.get("type", "private")

        inbound = InboundMessage(
            text=msg.get("text", ""),
            sender_id=str(sender.get("id", "")),
            channel="telegram",
            account_id=self.bot_token,
            peer_id=str(chat.get("id", "")),
            is_group=chat_type in ("group", "supergroup", "channel"),
            raw=update,
        )

        if self._gateway:
            self._gateway.submit(inbound)
        else:
            self._queue.put(inbound)

    def set_gateway(self, gateway: "Gateway") -> None:
        """Set the gateway this channel connects through."""
        self._gateway = gateway
