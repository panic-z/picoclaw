"""Tests for per-channel MessageFormatter implementations."""
from __future__ import annotations


from picoclaw.delivery.formatter import (
    Action,
    CLIFormatter,
    DiscordFormatter,
    FeishuFormatter,
    TelegramFormatter,
    WebSocketFormatter,
    get_formatter,
)


# ---------------------------------------------------------------------------
# CLIFormatter
# ---------------------------------------------------------------------------


def test_cli_critical():
    fmt = CLIFormatter()
    result = fmt.format("msg", "critical")
    assert isinstance(result, str)
    assert "[!!" in result or "\033[" in result  # red indicator present


def test_cli_low():
    fmt = CLIFormatter()
    result = fmt.format("msg", "low")
    assert "[-]" in result


def test_cli_actions():
    fmt = CLIFormatter()
    actions = [Action(label="Approve", payload="approve"), Action(label="Deny", payload="deny")]
    result = fmt.format("msg", "normal", actions=actions)
    assert "[1]" in result
    assert "[2]" in result
    assert "Approve" in result
    assert "Deny" in result


# ---------------------------------------------------------------------------
# FeishuFormatter
# ---------------------------------------------------------------------------


def test_feishu_structure():
    fmt = FeishuFormatter()
    result = fmt.format("hello", "normal")
    assert isinstance(result, dict)
    assert result["msg_type"] == "interactive"
    assert "card" in result


def test_feishu_critical_header():
    fmt = FeishuFormatter()
    result = fmt.format("hello", "critical")
    header_content = result["card"]["header"]["title"]["content"]
    assert "Critical" in header_content


def test_feishu_actions():
    fmt = FeishuFormatter()
    actions = [Action(label="OK", payload="ok")]
    result = fmt.format("hello", "normal", actions=actions)
    elements = result["card"]["elements"]
    action_elements = [e for e in elements if e.get("tag") == "action"]
    assert len(action_elements) == 1
    assert action_elements[0]["actions"][0]["text"]["content"] == "OK"


def test_feishu_no_actions():
    fmt = FeishuFormatter()
    result = fmt.format("hello", "normal")
    elements = result["card"]["elements"]
    action_elements = [e for e in elements if e.get("tag") == "action"]
    assert len(action_elements) == 0


# ---------------------------------------------------------------------------
# TelegramFormatter
# ---------------------------------------------------------------------------


def test_telegram_critical():
    fmt = TelegramFormatter()
    result = fmt.format("danger", "critical")
    assert isinstance(result, str)
    assert "🚨" in result
    # bold markers in MarkdownV2
    assert "*" in result


def test_telegram_special_chars_escaped():
    fmt = TelegramFormatter()
    result = fmt.format("hello.world", "normal")
    assert r"\." in result


# ---------------------------------------------------------------------------
# DiscordFormatter
# ---------------------------------------------------------------------------


def test_discord_embed_color_critical():
    fmt = DiscordFormatter()
    result = fmt.format("alert", "critical")
    assert isinstance(result, dict)
    assert result["embeds"][0]["color"] == 0xFF0000


def test_discord_embed_color_normal():
    fmt = DiscordFormatter()
    result = fmt.format("info", "normal")
    assert result["embeds"][0]["color"] == 0x00AA00


def test_discord_actions_footer():
    fmt = DiscordFormatter()
    actions = [Action(label="Yes", payload="yes"), Action(label="No", payload="no")]
    result = fmt.format("question", "high", actions=actions)
    footer = result["embeds"][0]["footer"]["text"]
    assert "Yes" in footer
    assert "No" in footer


# ---------------------------------------------------------------------------
# WebSocketFormatter
# ---------------------------------------------------------------------------


def test_websocket_structure():
    fmt = WebSocketFormatter()
    result = fmt.format("ping", "high", actions=[Action(label="Ack", payload="ack")])
    assert isinstance(result, dict)
    assert result["type"] == "message"
    assert result["urgency"] == "high"
    assert result["text"] == "ping"
    assert isinstance(result["actions"], list)
    assert result["actions"][0]["label"] == "Ack"
    assert result["actions"][0]["payload"] == "ack"


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def test_get_formatter_cli():
    fmt = get_formatter("cli")
    assert isinstance(fmt, CLIFormatter)


def test_get_formatter_unknown():
    fmt = get_formatter("custom_unknown_channel")
    assert isinstance(fmt, WebSocketFormatter)
