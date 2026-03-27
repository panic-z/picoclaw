from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)


class GitLocalMonitor(FeedMonitor):
    """Watches local git repos for uncommitted changes older than a threshold."""

    name = "git_local"
    interval = 300

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 300)
        self._repos: list[dict] = config.get("repos", [])
        self._stale_minutes: int = config.get("stale_threshold_minutes", 60)
        self._alerted: set[str] = set()
        for repo_cfg in self._repos:
            path_str = repo_cfg.get("path", "").strip()
            if not path_str:
                raise ValueError("git_local monitor: 'path' is required for each repo entry")
            path = Path(path_str).expanduser()
            if not path.exists():
                log.warning("git_local: repo path does not exist: %s", path)

    def poll(self) -> list[Event]:
        events: list[Event] = []
        for repo_cfg in self._repos:
            path = Path(repo_cfg.get("path", "")).expanduser()
            try:
                changed = self._get_changed_files(path)
                if not changed:
                    self._alerted.discard(str(path))
                    continue
                if str(path) in self._alerted:
                    continue
                last_commit = self._get_last_commit_time(path)
                idle_seconds = time.time() - last_commit
                idle_minutes = idle_seconds / 60
                if idle_minutes >= self._stale_minutes:
                    self._alerted.add(str(path))
                    events.append(Event(
                        type="git.uncommitted_stale",
                        source="git_local",
                        payload={
                            "repo_path": str(path),
                            "files_changed": len(changed),
                            "idle_minutes": round(idle_minutes, 1),
                        },
                        priority=Priority.NORMAL,
                    ))
            except Exception as exc:
                log.warning("git_local monitor error for %s: %s", path, exc)
        return events

    def _get_changed_files(self, path: Path) -> list[str]:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=path, capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip())
        return [line for line in result.stdout.splitlines() if line.strip()]

    def _get_last_commit_time(self, path: Path) -> float:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],
            cwd=path, capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return time.time()
        return float(result.stdout.strip())
