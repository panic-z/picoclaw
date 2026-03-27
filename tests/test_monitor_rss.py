import pytest
from unittest.mock import patch, MagicMock

from picoclaw.events import Priority
from picoclaw.monitors.builtin.rss import RSSMonitor


class TestRSSMonitor:
    def test_init(self):
        m = RSSMonitor(config={
            "feeds": [{"url": "https://example.com/feed.xml", "label": "test"}],
            "interval": 600,
        })
        assert m.name == "rss"
        assert m.interval == 600

    def test_poll_returns_new_items(self):
        feed_data = MagicMock()
        entry = MagicMock()
        entry.id = "item-1"
        entry.title = "Test Post"
        entry.link = "https://example.com/1"
        entry.get.return_value = "Summary text"
        entry.published = "Mon, 26 Mar 2026 12:00:00 GMT"
        feed_data.entries = [entry]
        feed_data.bozo = False

        m = RSSMonitor(config={
            "feeds": [{"url": "https://example.com/feed.xml", "label": "tech"}],
        })

        with patch("picoclaw.monitors.builtin.rss.feedparser") as mock_fp:
            mock_fp.parse.return_value = feed_data
            events = m.poll()

        assert len(events) == 1
        assert events[0].type == "feed.new_item"
        assert events[0].payload["title"] == "Test Post"
        assert events[0].payload["feed_label"] == "tech"
        assert events[0].source == "rss"

    def test_poll_deduplicates_seen_items(self):
        entry = MagicMock()
        entry.id = "item-1"
        entry.title = "Old Post"
        entry.link = "https://example.com/1"
        entry.get.return_value = ""
        entry.published = ""
        feed_data = MagicMock()
        feed_data.entries = [entry]
        feed_data.bozo = False

        m = RSSMonitor(config={
            "feeds": [{"url": "https://example.com/feed.xml", "label": "tech"}],
        })

        with patch("picoclaw.monitors.builtin.rss.feedparser") as mock_fp:
            mock_fp.parse.return_value = feed_data
            first = m.poll()
            second = m.poll()

        assert len(first) == 1
        assert len(second) == 0

    def test_poll_uses_link_as_fallback_id(self):
        entry = MagicMock()
        entry.id = None
        entry.link = "https://example.com/unique"
        entry.title = "No ID Post"
        entry.get.return_value = ""
        entry.published = ""
        feed_data = MagicMock()
        feed_data.entries = [entry]
        feed_data.bozo = False

        m = RSSMonitor(config={
            "feeds": [{"url": "https://example.com/feed.xml", "label": "x"}],
        })
        with patch("picoclaw.monitors.builtin.rss.feedparser") as mock_fp:
            mock_fp.parse.return_value = feed_data
            events = m.poll()
        assert len(events) == 1

    def test_poll_handles_empty_feed(self):
        feed_data = MagicMock()
        feed_data.entries = []
        feed_data.bozo = False
        m = RSSMonitor(config={"feeds": [{"url": "https://x.com/f", "label": "x"}]})
        with patch("picoclaw.monitors.builtin.rss.feedparser") as mock_fp:
            mock_fp.parse.return_value = feed_data
            events = m.poll()
        assert events == []

    def test_poll_handles_fetch_error(self):
        m = RSSMonitor(config={"feeds": [{"url": "https://x.com/f", "label": "x"}]})
        with patch("picoclaw.monitors.builtin.rss.feedparser") as mock_fp:
            mock_fp.parse.side_effect = Exception("network error")
            events = m.poll()
        assert events == []
