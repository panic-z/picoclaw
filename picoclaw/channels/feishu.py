import json
import time
import logging
from threading import Thread, Lock
from typing import TYPE_CHECKING

import httpx
from flask import Flask, request

from picoclaw.channels.base import Channel, InboundMessage, Media

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway

logger = logging.getLogger(__name__)


class FeishuChannel(Channel):
    """Feishu channel that connects through the Gateway."""

    name = "feishu"
    max_message_length = 30000

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        webhook_port: int = 8080,
        verification_token: str | None = None,
    ):
        self.app_id = app_id
        self.app_secret = app_secret
        self.webhook_port = webhook_port
        self.verification_token = verification_token

        self._start_lock = Lock()
        self._token_lock = Lock()
        self._access_token: str | None = None
        self._token_expires: float = 0
        self._gateway: "Gateway | None" = None
        self._server: Flask | None = None
        self._server_thread: Thread | None = None
        self._running = False

    def set_gateway(self, gateway: "Gateway") -> None:
        """Set the gateway this channel connects through."""
        self._gateway = gateway

    def start(self) -> None:
        with self._start_lock:
            if self._running:
                return
            self._running = True
            self._server = Flask(__name__)
            self._setup_routes()
            self._server_thread = Thread(target=self._run_server, daemon=True)
            self._server_thread.start()
            logger.info(f"Feishu webhook server started on port {self.webhook_port}")

    def _setup_routes(self) -> None:
        @self._server.route("/webhook", methods=["POST"])
        def webhook():
            data = request.get_json()
            result = self._handle_webhook(data)
            return result

    def _run_server(self) -> None:
        self._server.run(host="0.0.0.0", port=self.webhook_port, threaded=True)

    def receive(self) -> InboundMessage | None:
        """Legacy method - not used when connected through Gateway."""
        return None

    def _handle_webhook(self, data: dict) -> dict:
        if "challenge" in data:
            return {"challenge": data["challenge"]}

        event = data.get("event", {})
        msg = event.get("message", {})

        if not msg:
            return {"code": 0}

        content = self._parse_content(msg)

        sender = event.get("sender", {}).get("sender_id", {})
        inbound = InboundMessage(
            text=content["text"],
            sender_id=sender.get("open_id", ""),
            channel="feishu",
            account_id=self.app_id,
            peer_id=msg.get("chat_id", ""),
            is_group=msg.get("chat_type") == "group",
            media=content["media"],
            raw=data,
        )

        # Submit to gateway instead of queue
        if self._gateway:
            self._gateway.submit(inbound)
        else:
            logger.warning("Gateway not connected, message dropped")

        return {"code": 0}

    def _parse_content(self, msg: dict) -> dict:
        msg_type = msg.get("message_type", "text")
        content_str = msg.get("content", "{}")
        
        try:
            content = json.loads(content_str)
        except json.JSONDecodeError:
            content = {}

        text = ""
        media: list[Media] = []

        if msg_type == "text":
            text = content.get("text", "")
        elif msg_type == "image":
            image_key = content.get("image_key", "")
            media.append(Media(type="image", url=image_key))
        elif msg_type == "file":
            file_key = content.get("file_key", "")
            file_name = content.get("file_name", "")
            media.append(Media(type="file", url=file_key, name=file_name))
        elif msg_type == "post":
            text = self._flatten_post(content)

        return {"text": text, "media": media}

    def _flatten_post(self, content: dict) -> str:
        lines = []
        for lang_content in content.values():
            if isinstance(lang_content, dict):
                for item in lang_content.get("content", []):
                    for elem in item:
                        if elem.get("tag") == "text":
                            lines.append(elem.get("text", ""))
        return " ".join(lines)

    def _ensure_token(self) -> None:
        with self._token_lock:
            if time.time() < self._token_expires - 60:
                return

            resp = httpx.post(
                "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": self.app_id, "app_secret": self.app_secret},
            )
            data = resp.json()
            self._access_token = data.get("tenant_access_token")
            self._token_expires = time.time() + data.get("expire", 7200)

    def send(self, to: str, text: str, **kwargs) -> bool:
        try:
            self._ensure_token()
            
            with self._token_lock:
                token = self._access_token
            
            resp = httpx.post(
                "https://open.feishu.cn/open-apis/im/v1/messages",
                params={"receive_id_type": "chat_id"},
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "receive_id": to,
                    "msg_type": "text",
                    "content": json.dumps({"text": text}),
                },
            )
            result = resp.json()
            return result.get("code") == 0
        except Exception as e:
            logger.error(f"Failed to send Feishu message: {e}")
            return False

    def stop(self) -> None:
        with self._start_lock:
            self._running = False
            self._server_thread = None
