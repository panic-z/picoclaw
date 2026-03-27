# picoclaw/monitors/config.py
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)


class MonitorConfig:
    """Loads monitor configuration from .picoclaw/monitors.yaml."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.monitors_config: dict = {}

    def load(self) -> None:
        self.monitors_config = {}
        if not self._path.exists():
            log.debug("No monitors.yaml at %s", self._path)
            return
        content = self._path.read_text().strip()
        if not content:
            return
        try:
            data = yaml.safe_load(content)
            if data and "monitors" in data:
                self.monitors_config = data["monitors"] or {}
        except yaml.YAMLError:
            log.exception("Failed to parse monitors.yaml at %s", self._path)


def build_monitors_from_config(cfg: MonitorConfig) -> list["FeedMonitor"]:
    """Build and return enabled monitor instances from config."""
    monitors = []
    mc = cfg.monitors_config

    if mc.get("rss", {}).get("enabled", False):
        from picoclaw.monitors.builtin.rss import RSSMonitor
        monitors.append(RSSMonitor(config=mc["rss"]))

    if mc.get("github", {}).get("enabled", False):
        from picoclaw.monitors.builtin.github import GitHubMonitor
        token_env = mc["github"].get("token_env", "GITHUB_TOKEN")
        token = os.getenv(token_env)
        github_cfg = dict(mc["github"])
        if token:
            github_cfg["token"] = token
        monitors.append(GitHubMonitor(config=github_cfg))

    if mc.get("git_local", {}).get("enabled", False):
        from picoclaw.monitors.builtin.git_local import GitLocalMonitor
        monitors.append(GitLocalMonitor(config=mc["git_local"]))

    if mc.get("system", {}).get("enabled", False):
        from picoclaw.monitors.builtin.system import SystemMonitor
        monitors.append(SystemMonitor(config=mc["system"]))

    if mc.get("focus", {}).get("enabled", False):
        from picoclaw.monitors.builtin.system import FocusMonitor
        monitors.append(FocusMonitor(config=mc.get("focus", {})))

    if mc.get("calendar", {}).get("enabled", False):
        from picoclaw.monitors.builtin.calendar import CalendarMonitor
        monitors.append(CalendarMonitor(config=mc["calendar"]))

    return monitors
