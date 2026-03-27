"""Per-channel message formatters for picoclaw delivery."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class Action:
    label: str
    payload: str


class MessageFormatter(ABC):
    @abstractmethod
    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> Any:
        """Format message for the target channel. Return type varies by channel."""


# ---------------------------------------------------------------------------
# ANSI helpers
# ---------------------------------------------------------------------------

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RED = "\033[31m"
_YELLOW = "\033[33m"


class CLIFormatter(MessageFormatter):
    """Returns an ANSI-colored string."""

    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> str:
        if urgency == "critical":
            prefix = f"{_BOLD}{_RED}[!!]{_RESET} "
        elif urgency == "high":
            prefix = f"{_YELLOW}[!]{_RESET} "
        elif urgency == "low":
            prefix = f"{_DIM}[-]{_RESET} "
        else:
            prefix = ""

        text = f"{prefix}{message}"

        if actions:
            parts = [f"[{i + 1}] {a.label}" for i, a in enumerate(actions)]
            text += "\n" + "  ".join(parts)

        return text


# ---------------------------------------------------------------------------
# Feishu / Lark interactive card
# ---------------------------------------------------------------------------

_FEISHU_URGENCY_LABELS: dict[str, str] = {
    "critical": "🚨 Critical",
    "high": "⚠️ High",
    "normal": "",
    "low": "",
}


class FeishuFormatter(MessageFormatter):
    """Returns a Feishu interactive card dict."""

    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> dict[str, Any]:
        urgency_label = _FEISHU_URGENCY_LABELS.get(urgency, "")
        elements: list[dict[str, Any]] = [
            {"tag": "div", "text": {"tag": "lark_md", "content": message}}
        ]
        if actions:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": a.label},
                            "value": a.payload,
                        }
                        for a in actions
                    ],
                }
            )
        return {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": urgency_label}
                },
                "elements": elements,
            },
        }


# ---------------------------------------------------------------------------
# Telegram MarkdownV2
# ---------------------------------------------------------------------------

# Characters that must be escaped in MarkdownV2
_TG_ESCAPE_RE = re.compile(r"([_*\[\]()~`>#+\-=|{}.!])")


def _tg_escape(text: str) -> str:
    return _TG_ESCAPE_RE.sub(r"\\\1", text)


class TelegramFormatter(MessageFormatter):
    """Returns a Telegram MarkdownV2-formatted string."""

    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> str:
        escaped = _tg_escape(message)

        if urgency == "critical":
            text = f"*🚨 {escaped}*"
        elif urgency == "high":
            text = f"⚠️ {escaped}"
        else:
            text = escaped

        if actions:
            action_lines = "\n".join(
                f"/{re.sub(r'[^a-zA-Z0-9_]', '_', a.label.lower())}"
                for a in actions
            )
            text += f"\n{action_lines}"

        return text


# ---------------------------------------------------------------------------
# Discord embed
# ---------------------------------------------------------------------------

_DISCORD_COLORS = {
    "critical": 0xFF0000,
    "high": 0xFF8800,
    "normal": 0x00AA00,
    "low": 0x888888,
}


class DiscordFormatter(MessageFormatter):
    """Returns a Discord embed dict."""

    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> dict[str, Any]:
        color = _DISCORD_COLORS.get(urgency, _DISCORD_COLORS["normal"])
        embed: dict[str, Any] = {
            "description": message,
            "color": color,
        }
        if actions:
            embed["footer"] = {"text": "Actions: " + " | ".join(a.label for a in actions)}
        return {"embeds": [embed]}


# ---------------------------------------------------------------------------
# WebSocket JSON
# ---------------------------------------------------------------------------


class WebSocketFormatter(MessageFormatter):
    """Returns a plain JSON-serialisable dict."""

    def format(
        self,
        message: str,
        urgency: str = "normal",
        actions: list[Action] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "message",
            "urgency": urgency,
            "text": message,
            "actions": [{"label": a.label, "payload": a.payload} for a in actions]
            if actions
            else [],
        }


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_FORMATTER_MAP: dict[str, type[MessageFormatter]] = {
    "cli": CLIFormatter,
    "feishu": FeishuFormatter,
    "telegram": TelegramFormatter,
    "discord": DiscordFormatter,
    "websocket": WebSocketFormatter,
}


def get_formatter(channel_type: str) -> MessageFormatter:
    """Return the appropriate formatter for *channel_type*.

    Falls back to WebSocketFormatter for unknown channel types.
    """
    cls = _FORMATTER_MAP.get(channel_type.lower(), WebSocketFormatter)
    return cls()
