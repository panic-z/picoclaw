from __future__ import annotations

import logging

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

try:
    import requests
except ImportError:
    requests = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

_REASON_TO_TYPE = {
    "ci_activity": "github.ci_activity",
    "review_requested": "github.pr_review_requested",
    "mention": "github.mention",
    "assign": "github.assigned",
    "subscribed": "github.subscribed",
}

_DEFAULT_WATCH = {"github.ci_activity", "github.pr_review_requested", "github.mention"}


class GitHubMonitor(FeedMonitor):
    """Polls GitHub notifications API and emits github.* events."""

    name = "github"
    interval = 120

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 120)
        self._token: str | None = config.get("token")
        self._watch: set[str] = set(config.get("watch", list(_DEFAULT_WATCH)))
        self._seen: set[str] = set()
        self._last_modified: str | None = None

    def poll(self) -> list[Event]:
        if not self._token:
            log.debug("GitHubMonitor: no token configured, skipping")
            return []
        if requests is None:
            log.warning("requests not installed — GitHub monitor inactive. pip install requests")
            return []

        headers = {"Authorization": f"token {self._token}", "Accept": "application/vnd.github+json"}
        if self._last_modified:
            headers["If-Modified-Since"] = self._last_modified

        try:
            resp = requests.get("https://api.github.com/notifications", headers=headers, timeout=10)
            if resp.status_code == 304:
                return []  # nothing changed, this is normal
            if not resp.ok:
                log.warning("GitHub API returned %d", resp.status_code)
                return []
            self._last_modified = resp.headers.get("Last-Modified")
            notifications = resp.json()
        except Exception as exc:
            log.warning("GitHub notifications fetch failed: %s", exc)
            return []

        events: list[Event] = []
        for n in notifications:
            nid = n.get("id", "")
            if nid in self._seen:
                continue
            self._seen.add(nid)
            if len(self._seen) > 1000:
                self._seen = set(list(self._seen)[-1000:])

            reason = n.get("reason", "")
            subject = n.get("subject", {})
            repo = n.get("repository", {}).get("full_name", "")
            event_type = _REASON_TO_TYPE.get(reason)

            if event_type is None:
                subject_type = subject.get("type", "")
                if subject_type == "CheckSuite":
                    event_type = "github.ci_activity"
                elif subject_type == "PullRequest" and reason == "review_requested":
                    event_type = "github.pr_review_requested"
                else:
                    event_type = "github.notification"

            events.append(Event(
                type=event_type,
                source="github",
                payload={
                    "repo": repo,
                    "event_detail": subject.get("title", ""),
                    "url": subject.get("url", ""),
                    "actor": reason,
                    "reason": reason,
                },
                priority=Priority.HIGH if event_type in ("github.ci_activity", "github.pr_review_requested") else Priority.NORMAL,
            ))
        return events
