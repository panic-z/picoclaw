from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import yaml


class Availability(str, Enum):
    ALWAYS = "always"
    SESSION_ONLY = "session_only"


@dataclass
class ChannelMeta:
    name: str
    channel_type: str
    capabilities: list[str]
    availability: Availability
    urgency_ceiling: str
    push_capable: bool
    enabled: bool = True
    extra: dict = field(default_factory=dict)


_URGENCY_ORDER: dict[str, int] = {
    "critical": 3,
    "high": 2,
    "normal": 1,
    "low": 0,
}


class ChannelRegistry:
    """
    Holds metadata for all configured channels.
    Loaded from {base_dir}/channels.yaml, with sensible built-in defaults
    for cli, feishu, websocket.
    """

    _DEFAULTS: dict[str, dict] = {
        "cli": {
            "type": "cli",
            "capabilities": ["text", "code_blocks", "interactive"],
            "availability": "session_only",
            "urgency_ceiling": "normal",
            "push_capable": False,
        },
        "feishu": {
            "type": "feishu",
            "capabilities": ["text", "rich_cards", "buttons"],
            "availability": "always",
            "urgency_ceiling": "critical",
            "push_capable": True,
        },
        "telegram": {
            "type": "telegram",
            "capabilities": ["text", "markdown", "buttons", "voice_notes"],
            "availability": "always",
            "urgency_ceiling": "critical",
            "push_capable": True,
        },
        "discord": {
            "type": "discord",
            "capabilities": ["text", "embeds", "reactions"],
            "availability": "always",
            "urgency_ceiling": "high",
            "push_capable": True,
        },
        "websocket": {
            "type": "websocket",
            "capabilities": ["text", "json", "streaming"],
            "availability": "session_only",
            "urgency_ceiling": "normal",
            "push_capable": False,
        },
        "gateway": {
            "type": "gateway",
            "capabilities": ["text", "json"],
            "availability": "session_only",
            "urgency_ceiling": "normal",
            "push_capable": False,
        },
    }

    def __init__(self, base_dir: Path | None = None) -> None:
        self._channels: dict[str, ChannelMeta] = {}
        self._available: dict[str, bool] = {}
        self._load_defaults()
        if base_dir is not None:
            self._load_yaml(base_dir / "channels.yaml")

    def _load_defaults(self) -> None:
        for name, cfg in self._DEFAULTS.items():
            self._channels[name] = self._build_meta(name, cfg)

    def _load_yaml(self, path: Path) -> None:
        if not path.exists():
            return
        with path.open() as fh:
            data = yaml.safe_load(fh) or {}
        channels_cfg: dict[str, Any] = data.get("channels", {}) or {}
        for name, overrides in channels_cfg.items():
            overrides = overrides or {}
            if name in self._channels:
                # Merge overrides into the existing entry
                existing = self._channels[name]
                merged = {
                    "type": overrides.get("type", existing.channel_type),
                    "capabilities": overrides.get("capabilities", existing.capabilities),
                    "availability": overrides.get("availability", existing.availability.value),
                    "urgency_ceiling": overrides.get("urgency_ceiling", existing.urgency_ceiling),
                    "push_capable": overrides.get("push_capable", existing.push_capable),
                    "enabled": overrides.get("enabled", existing.enabled),
                }
                extra = {k: v for k, v in overrides.items() if k not in merged and k != "type"}
                merged["extra"] = {**existing.extra, **extra}
                self._channels[name] = self._build_meta(name, merged)
            else:
                self._channels[name] = self._build_meta(name, overrides)

    @staticmethod
    def _build_meta(name: str, cfg: dict[str, Any]) -> ChannelMeta:
        availability_raw = cfg.get("availability", "session_only")
        if isinstance(availability_raw, Availability):
            availability = availability_raw
        else:
            availability = Availability(availability_raw)

        known_keys = {"type", "capabilities", "availability", "urgency_ceiling", "push_capable", "enabled", "extra"}
        extra = cfg.get("extra", {}) or {}
        extra.update({k: v for k, v in cfg.items() if k not in known_keys})

        return ChannelMeta(
            name=name,
            channel_type=cfg.get("type", name),
            capabilities=list(cfg.get("capabilities", [])),
            availability=availability,
            urgency_ceiling=cfg.get("urgency_ceiling", "normal"),
            push_capable=bool(cfg.get("push_capable", False)),
            enabled=bool(cfg.get("enabled", True)),
            extra=extra,
        )

    def get(self, name: str) -> ChannelMeta | None:
        return self._channels.get(name)

    def all(self) -> list[ChannelMeta]:
        return list(self._channels.values())

    def push_capable_channels(self) -> list[ChannelMeta]:
        return [m for m in self._channels.values() if m.push_capable and m.enabled]

    def channels_for_urgency(self, urgency: str) -> list[ChannelMeta]:
        """Return channels whose urgency_ceiling >= urgency."""
        threshold = _URGENCY_ORDER.get(urgency, 0)
        return [
            m for m in self._channels.values()
            if _URGENCY_ORDER.get(m.urgency_ceiling, 0) >= threshold
        ]

    def mark_available(self, name: str, available: bool) -> None:
        self._available[name] = available

    def is_available(self, name: str) -> bool:
        meta = self._channels.get(name)
        if meta is None or not meta.enabled:
            return False
        return self._available.get(name, False)
