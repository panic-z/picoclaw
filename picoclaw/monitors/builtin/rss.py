from __future__ import annotations

import logging

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

try:
    import feedparser
except ImportError:
    feedparser = None  # type: ignore[assignment]

log = logging.getLogger(__name__)


class RSSMonitor(FeedMonitor):
    """Polls RSS/Atom feeds and emits feed.new_item events for new entries."""

    name = "rss"
    interval = 600

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 600)
        self._feeds: list[dict] = config.get("feeds", [])
        self._seen: dict[str, set[str]] = {}

    def poll(self) -> list[Event]:
        if feedparser is None:
            log.warning("feedparser not installed — RSS monitor inactive. pip install feedparser")
            return []

        events: list[Event] = []
        for feed_cfg in self._feeds:
            url = feed_cfg.get("url", "")
            label = feed_cfg.get("label", url)
            seen = self._seen.setdefault(url, set())
            try:
                data = feedparser.parse(url)
                for entry in data.entries:
                    item_id = getattr(entry, "id", None) or getattr(entry, "link", None) or ""
                    if not item_id or item_id in seen:
                        continue
                    seen.add(item_id)
                    if len(seen) > 1000:
                        self._seen[url] = set(list(seen)[-1000:])
                    events.append(Event(
                        type="feed.new_item",
                        source="rss",
                        payload={
                            "feed_label": label,
                            "title": getattr(entry, "title", ""),
                            "url": getattr(entry, "link", ""),
                            "summary": entry.get("summary", ""),
                            "published": getattr(entry, "published", ""),
                        },
                        priority=Priority.NORMAL,
                    ))
            except Exception as exc:
                log.warning("RSS feed %s failed: %s", url, exc)
        return events
