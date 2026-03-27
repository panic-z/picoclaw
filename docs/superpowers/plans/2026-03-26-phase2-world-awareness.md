# Phase 2: World Awareness — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a pluggable feed-monitor framework with five built-in monitors (RSS, GitHub, local git, macOS system/focus, macOS calendar) that publish events into the existing EventBus, wired into cli/main.py via a `monitors.yaml` config file.

**Architecture:** A new `picoclaw/monitors/` package provides `FeedMonitor` (abstract base), `MonitorRunner` (one polling thread per monitor, exponential backoff, 10-failure disable), and five concrete monitors. Each monitor returns `list[Event]` from `poll()` and tracks "last seen" state to avoid duplicates. `MonitorRunner` registers in the existing `EventBus`; the heartbeat triage engine already drains it.

**Tech Stack:** Python 3.11+, threading, `feedparser` (RSS), `requests` (GitHub API), `subprocess` (git/icalBuddy/ioreg), `yaml`, pytest, existing picoclaw EventBus/Event infrastructure.

---

## File Structure

| Action | Path | Responsibility |
|---|---|---|
| Create | `picoclaw/monitors/__init__.py` | Package init, re-exports |
| Create | `picoclaw/monitors/base.py` | `FeedMonitor` ABC, `MonitorState` dataclass |
| Create | `picoclaw/monitors/runner.py` | `MonitorRunner` — thread-per-monitor, backoff, disable |
| Create | `picoclaw/monitors/builtin/rss.py` | `RSSMonitor` — feedparser, last_seen_id per feed |
| Create | `picoclaw/monitors/builtin/github.py` | `GitHubMonitor` — GitHub notifications API |
| Create | `picoclaw/monitors/builtin/git_local.py` | `GitLocalMonitor` — local repo stale changes |
| Create | `picoclaw/monitors/builtin/system.py` | `SystemMonitor` + `FocusMonitor` — macOS idle/battery/focus |
| Create | `picoclaw/monitors/builtin/calendar.py` | `CalendarMonitor` — icalBuddy CLI |
| Create | `picoclaw/monitors/builtin/__init__.py` | Package init |
| Create | `picoclaw/monitors/config.py` | `MonitorConfig` loader — reads `.picoclaw/monitors.yaml` |
| Modify | `picoclaw/cli/main.py` | Wire MonitorRunner + monitors at startup |
| Create | `.picoclaw/monitors.yaml` | Example config file |
| Create | `tests/test_monitor_base.py` | FeedMonitor + MonitorRunner unit tests |
| Create | `tests/test_monitor_rss.py` | RSSMonitor unit tests |
| Create | `tests/test_monitor_github.py` | GitHubMonitor unit tests |
| Create | `tests/test_monitor_git_local.py` | GitLocalMonitor unit tests |
| Create | `tests/test_monitor_system.py` | SystemMonitor + FocusMonitor unit tests |
| Create | `tests/test_monitor_calendar.py` | CalendarMonitor unit tests |
| Create | `tests/test_monitor_integration.py` | MonitorRunner + EventBus integration test |

---

## Task 1: FeedMonitor Base + MonitorRunner

**Files:**
- Create: `picoclaw/monitors/__init__.py`
- Create: `picoclaw/monitors/base.py`
- Create: `picoclaw/monitors/runner.py`
- Create: `picoclaw/monitors/builtin/__init__.py`
- Test: `tests/test_monitor_base.py`

- [ ] **Step 1: Create package inits**

```python
# picoclaw/monitors/__init__.py
from picoclaw.monitors.base import FeedMonitor, MonitorState
from picoclaw.monitors.runner import MonitorRunner

__all__ = ["FeedMonitor", "MonitorState", "MonitorRunner"]
```

```python
# picoclaw/monitors/builtin/__init__.py
```

- [ ] **Step 2: Write failing tests**

```python
# tests/test_monitor_base.py
import time
import threading
import pytest
from unittest.mock import MagicMock, patch

from picoclaw.events import Event, EventBus, Priority
from picoclaw.monitors.base import FeedMonitor, MonitorState
from picoclaw.monitors.runner import MonitorRunner


class DummyMonitor(FeedMonitor):
    name = "dummy"
    interval = 1

    def __init__(self):
        super().__init__(config={})
        self.poll_count = 0
        self.events_to_return = []

    def poll(self) -> list:
        self.poll_count += 1
        return list(self.events_to_return)


class TestMonitorState:
    def test_initial_state(self):
        state = MonitorState(name="test")
        assert state.name == "test"
        assert state.enabled is True
        assert state.error_count == 0
        assert state.last_poll_at == 0.0
        assert state.disabled_reason is None

    def test_should_poll_when_interval_elapsed(self):
        state = MonitorState(name="test", interval=10)
        state.last_poll_at = time.time() - 15
        assert state.should_poll() is True

    def test_should_not_poll_when_interval_not_elapsed(self):
        state = MonitorState(name="test", interval=60)
        state.last_poll_at = time.time() - 10
        assert state.should_poll() is False

    def test_should_not_poll_when_disabled(self):
        state = MonitorState(name="test", interval=1)
        state.enabled = False
        state.last_poll_at = 0
        assert state.should_poll() is False


class TestFeedMonitor:
    def test_abstract_requires_poll(self):
        with pytest.raises(TypeError):
            FeedMonitor(config={})

    def test_concrete_poll_called(self):
        m = DummyMonitor()
        events = m.poll()
        assert m.poll_count == 1

    def test_setup_teardown_noop(self):
        m = DummyMonitor()
        m.setup()
        m.teardown()


class TestMonitorRunner:
    def test_register_and_status(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        m = DummyMonitor()
        runner.register(m)
        status = runner.status()
        assert "dummy" in status

    def test_stop_before_start_is_safe(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        runner.stop()

    def test_publishes_events_to_bus(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)
        m = DummyMonitor()
        m.events_to_return = [Event(type="test.event", source="dummy", payload={})]
        runner.register(m)
        runner._poll_monitor(m)
        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "test.event"

    def test_error_increments_error_count(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        runner._poll_monitor(m)
        assert runner._states["failing"].error_count == 1

    def test_disables_after_ten_failures(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        for _ in range(10):
            runner._poll_monitor(m)
        state = runner._states["failing"]
        assert state.enabled is False
        assert state.disabled_reason is not None

    def test_disable_emits_event(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class FailingMonitor(FeedMonitor):
            name = "failing"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                raise RuntimeError("oops")

        m = FailingMonitor()
        runner.register(m)
        for _ in range(10):
            runner._poll_monitor(m)
        events = bus.drain()
        types = [e.type for e in events]
        assert "monitor.disabled" in types
```

- [ ] **Step 3: Run tests to verify they fail**

```
pytest tests/test_monitor_base.py -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'picoclaw.monitors'`

- [ ] **Step 4: Implement base.py**

```python
# picoclaw/monitors/base.py
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class MonitorState:
    """Runtime state for a single monitor."""
    name: str
    interval: int = 60
    enabled: bool = True
    error_count: int = 0
    last_poll_at: float = 0.0
    disabled_reason: str | None = None

    def should_poll(self) -> bool:
        if not self.enabled:
            return False
        return (time.time() - self.last_poll_at) >= self.interval


class FeedMonitor(ABC):
    """Abstract base for all feed monitors."""

    name: str = "unnamed"
    interval: int = 60

    def __init__(self, config: dict) -> None:
        self._config = config

    @abstractmethod
    def poll(self) -> list:
        """Check source, return new events since last poll."""

    def setup(self) -> None:
        """Optional one-time initialization."""

    def teardown(self) -> None:
        """Optional cleanup."""
```

- [ ] **Step 5: Implement runner.py**

```python
# picoclaw/monitors/runner.py
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor, MonitorState

if TYPE_CHECKING:
    from picoclaw.events import EventBus

log = logging.getLogger(__name__)

_MAX_ERRORS = 10
_MAX_BACKOFF = 300


class MonitorRunner:
    """Manages polling threads for all registered monitors."""

    def __init__(self, event_bus: "EventBus") -> None:
        self._bus = event_bus
        self._monitors: list[FeedMonitor] = []
        self._states: dict[str, MonitorState] = {}
        self._threads: list[threading.Thread] = []
        self._shutdown = threading.Event()

    def register(self, monitor: FeedMonitor) -> None:
        """Register a monitor. Must be called before start()."""
        self._monitors.append(monitor)
        self._states[monitor.name] = MonitorState(
            name=monitor.name,
            interval=monitor.interval,
        )

    def start(self) -> None:
        """Start one polling thread per monitor."""
        self._shutdown.clear()
        for monitor in self._monitors:
            t = threading.Thread(
                target=self._run_monitor,
                args=(monitor,),
                daemon=True,
                name=f"monitor-{monitor.name}",
            )
            t.start()
            self._threads.append(t)
        log.info("MonitorRunner started %d monitors", len(self._monitors))

    def stop(self) -> None:
        """Signal all monitor threads to stop and wait."""
        self._shutdown.set()
        for t in self._threads:
            t.join(timeout=5)
        self._threads.clear()

    def status(self) -> dict:
        """Return health status for all monitors."""
        return {
            name: {
                "enabled": state.enabled,
                "error_count": state.error_count,
                "last_poll_at": state.last_poll_at,
                "disabled_reason": state.disabled_reason,
            }
            for name, state in self._states.items()
        }

    def _run_monitor(self, monitor: FeedMonitor) -> None:
        """Polling loop for a single monitor thread."""
        try:
            monitor.setup()
        except Exception:
            log.exception("Monitor %s setup failed", monitor.name)

        while not self._shutdown.is_set():
            state = self._states[monitor.name]
            if state.should_poll():
                self._poll_monitor(monitor)
            self._shutdown.wait(timeout=1)

        try:
            monitor.teardown()
        except Exception:
            log.exception("Monitor %s teardown failed", monitor.name)

    def _poll_monitor(self, monitor: FeedMonitor) -> None:
        """Execute one poll cycle. Updates state and publishes events."""
        state = self._states[monitor.name]
        try:
            events = monitor.poll()
            state.last_poll_at = time.time()
            state.error_count = 0
            for event in events:
                self._bus.publish(event)
        except Exception as exc:
            state.error_count += 1
            state.last_poll_at = time.time()
            log.warning("Monitor %s poll failed (#%d): %s", monitor.name, state.error_count, exc)
            if state.error_count >= _MAX_ERRORS:
                state.enabled = False
                state.disabled_reason = str(exc)
                log.error("Monitor %s disabled after %d failures", monitor.name, _MAX_ERRORS)
                self._bus.publish(Event(
                    type="monitor.disabled",
                    source="monitor_runner",
                    payload={"monitor": monitor.name, "reason": str(exc)},
                    priority=Priority.HIGH,
                ))
```

- [ ] **Step 6: Run tests to verify they pass**

```
pytest tests/test_monitor_base.py -v
```
Expected: 13 passed

- [ ] **Step 7: Commit**

```bash
git add picoclaw/monitors/__init__.py picoclaw/monitors/base.py picoclaw/monitors/runner.py picoclaw/monitors/builtin/__init__.py tests/test_monitor_base.py
git commit -m "feat: add FeedMonitor base class and MonitorRunner"
```

---

## Task 2: RSSMonitor

**Files:**
- Create: `picoclaw/monitors/builtin/rss.py`
- Test: `tests/test_monitor_rss.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_monitor_rss.py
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
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_rss.py -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'picoclaw.monitors.builtin.rss'`

- [ ] **Step 3: Implement RSSMonitor**

```python
# picoclaw/monitors/builtin/rss.py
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
        # per-feed set of seen item IDs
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_monitor_rss.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/monitors/builtin/rss.py tests/test_monitor_rss.py
git commit -m "feat: add RSSMonitor for polling RSS/Atom feeds"
```

---

## Task 3: GitHubMonitor

**Files:**
- Create: `picoclaw/monitors/builtin/github.py`
- Test: `tests/test_monitor_github.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_monitor_github.py
import pytest
from unittest.mock import patch, MagicMock

from picoclaw.events import Priority
from picoclaw.monitors.builtin.github import GitHubMonitor


class TestGitHubMonitor:
    def test_init(self):
        m = GitHubMonitor(config={"token": "ghp_test", "interval": 120})
        assert m.name == "github"
        assert m.interval == 120

    def test_poll_returns_empty_when_no_token(self):
        m = GitHubMonitor(config={})
        events = m.poll()
        assert events == []

    def test_poll_parses_ci_failure(self):
        notification = {
            "id": "n1",
            "reason": "ci_activity",
            "subject": {
                "type": "CheckSuite",
                "title": "CI failed on main",
                "url": "https://api.github.com/repos/owner/repo/check-suites/1",
            },
            "repository": {"full_name": "owner/repo"},
            "updated_at": "2026-03-26T12:00:00Z",
        }
        m = GitHubMonitor(config={"token": "ghp_test", "watch": ["ci_failed"]})
        with patch("picoclaw.monitors.builtin.github.requests") as mock_req:
            resp = MagicMock()
            resp.ok = True
            resp.json.return_value = [notification]
            resp.headers = {"Last-Modified": "Wed, 26 Mar 2026 12:00:00 GMT"}
            mock_req.get.return_value = resp
            events = m.poll()

        assert any(e.type == "github.ci_failed" for e in events)
        ev = next(e for e in events if e.type == "github.ci_failed")
        assert ev.payload["repo"] == "owner/repo"
        assert ev.priority == Priority.HIGH

    def test_poll_deduplicates_seen_notifications(self):
        notification = {
            "id": "n1",
            "reason": "ci_activity",
            "subject": {"type": "CheckSuite", "title": "CI", "url": ""},
            "repository": {"full_name": "owner/repo"},
            "updated_at": "2026-03-26T12:00:00Z",
        }
        m = GitHubMonitor(config={"token": "ghp_test"})
        with patch("picoclaw.monitors.builtin.github.requests") as mock_req:
            resp = MagicMock()
            resp.ok = True
            resp.json.return_value = [notification]
            resp.headers = {}
            mock_req.get.return_value = resp
            first = m.poll()
            second = m.poll()

        assert len(first) >= 1
        assert len(second) == 0

    def test_poll_handles_api_error(self):
        m = GitHubMonitor(config={"token": "ghp_test"})
        with patch("picoclaw.monitors.builtin.github.requests") as mock_req:
            mock_req.get.side_effect = Exception("timeout")
            events = m.poll()
        assert events == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_github.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement GitHubMonitor**

```python
# picoclaw/monitors/builtin/github.py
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
    "ci_activity": "github.ci_failed",
    "review_requested": "github.pr_review",
    "mention": "github.mention",
}

_DEFAULT_WATCH = {"ci_failed", "pr_review_requested", "mention"}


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

            reason = n.get("reason", "")
            subject = n.get("subject", {})
            repo = n.get("repository", {}).get("full_name", "")
            event_type = _REASON_TO_TYPE.get(reason)

            if event_type is None:
                subject_type = subject.get("type", "")
                if subject_type == "CheckSuite":
                    event_type = "github.ci_failed"
                elif subject_type == "PullRequest" and reason == "review_requested":
                    event_type = "github.pr_review"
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
                },
                priority=Priority.HIGH if event_type in ("github.ci_failed", "github.pr_review") else Priority.NORMAL,
            ))
        return events
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_monitor_github.py -v
```
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/monitors/builtin/github.py tests/test_monitor_github.py
git commit -m "feat: add GitHubMonitor for GitHub notifications API"
```

---

## Task 4: GitLocalMonitor

**Files:**
- Create: `picoclaw/monitors/builtin/git_local.py`
- Test: `tests/test_monitor_git_local.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_monitor_git_local.py
import pytest
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

from picoclaw.monitors.builtin.git_local import GitLocalMonitor


class TestGitLocalMonitor:
    def test_init(self):
        m = GitLocalMonitor(config={
            "repos": [{"path": "/tmp/repo"}],
            "stale_threshold_minutes": 30,
        })
        assert m.name == "git_local"

    def test_poll_returns_empty_when_no_repos(self):
        m = GitLocalMonitor(config={})
        events = m.poll()
        assert events == []

    def test_poll_detects_stale_uncommitted_changes(self, tmp_path):
        m = GitLocalMonitor(config={
            "repos": [{"path": str(tmp_path)}],
            "stale_threshold_minutes": 0,
        })
        with patch.object(m, "_get_changed_files", return_value=["README.md"]):
            with patch.object(m, "_get_last_commit_time", return_value=time.time() - 3600):
                events = m.poll()

        assert len(events) == 1
        assert events[0].type == "git.uncommitted_stale"
        assert events[0].payload["files_changed"] == 1

    def test_poll_returns_empty_when_no_changes(self, tmp_path):
        m = GitLocalMonitor(config={
            "repos": [{"path": str(tmp_path)}],
            "stale_threshold_minutes": 60,
        })
        with patch.object(m, "_get_changed_files", return_value=[]):
            events = m.poll()
        assert events == []

    def test_poll_returns_empty_when_changes_not_stale(self, tmp_path):
        m = GitLocalMonitor(config={
            "repos": [{"path": str(tmp_path)}],
            "stale_threshold_minutes": 60,
        })
        with patch.object(m, "_get_changed_files", return_value=["file.py"]):
            with patch.object(m, "_get_last_commit_time", return_value=time.time() - 10):
                events = m.poll()
        assert events == []

    def test_poll_handles_git_error(self, tmp_path):
        m = GitLocalMonitor(config={
            "repos": [{"path": str(tmp_path)}],
        })
        with patch.object(m, "_get_changed_files", side_effect=Exception("not a git repo")):
            events = m.poll()
        assert events == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_git_local.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement GitLocalMonitor**

```python
# picoclaw/monitors/builtin/git_local.py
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_monitor_git_local.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/monitors/builtin/git_local.py tests/test_monitor_git_local.py
git commit -m "feat: add GitLocalMonitor for local git repo stale change detection"
```

---

## Task 5: SystemMonitor + FocusMonitor (macOS)

**Files:**
- Create: `picoclaw/monitors/builtin/system.py`
- Test: `tests/test_monitor_system.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_monitor_system.py
import pytest
from unittest.mock import patch, MagicMock

from picoclaw.monitors.builtin.system import SystemMonitor, FocusMonitor


class TestSystemMonitor:
    def test_init(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 15, "interval": 30})
        assert m.name == "system"
        assert m.interval == 30

    def test_poll_emits_idle_event_when_threshold_exceeded(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 1})
        with patch.object(m, "_get_idle_seconds", return_value=120):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        assert any(e.type == "system.idle" for e in events)

    def test_poll_emits_active_event_on_return_from_idle(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 1})
        m._was_idle = True
        with patch.object(m, "_get_idle_seconds", return_value=5):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        assert any(e.type == "system.active" for e in events)

    def test_poll_emits_low_battery_event(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 60})
        with patch.object(m, "_get_idle_seconds", return_value=0):
            with patch.object(m, "_get_battery_level", return_value=15):
                events = m.poll()
        assert any(e.type == "system.low_battery" for e in events)

    def test_poll_no_events_on_normal_state(self):
        m = SystemMonitor(config={"idle_threshold_minutes": 60})
        m._low_battery_alerted = False
        with patch.object(m, "_get_idle_seconds", return_value=0):
            with patch.object(m, "_get_battery_level", return_value=80):
                events = m.poll()
        idle_or_battery = [e for e in events if e.type in ("system.idle", "system.low_battery")]
        assert idle_or_battery == []

    def test_poll_handles_ioreg_error(self):
        m = SystemMonitor(config={})
        with patch.object(m, "_get_idle_seconds", side_effect=Exception("ioreg not found")):
            with patch.object(m, "_get_battery_level", return_value=100):
                events = m.poll()
        assert events == []


class TestFocusMonitor:
    def test_init(self):
        m = FocusMonitor(config={"interval": 30})
        assert m.name == "focus"

    def test_poll_emits_focus_changed_on_mode_change(self):
        m = FocusMonitor(config={})
        m._last_mode = "off"
        with patch.object(m, "_get_focus_mode", return_value="do_not_disturb"):
            events = m.poll()
        assert len(events) == 1
        assert events[0].type == "system.focus_changed"
        assert events[0].payload["mode"] == "do_not_disturb"
        assert events[0].payload["previous_mode"] == "off"

    def test_poll_no_event_when_mode_unchanged(self):
        m = FocusMonitor(config={})
        m._last_mode = "work"
        with patch.object(m, "_get_focus_mode", return_value="work"):
            events = m.poll()
        assert events == []

    def test_poll_handles_error(self):
        m = FocusMonitor(config={})
        with patch.object(m, "_get_focus_mode", side_effect=Exception("osascript failed")):
            events = m.poll()
        assert events == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_system.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement SystemMonitor + FocusMonitor**

```python
# picoclaw/monitors/builtin/system.py
from __future__ import annotations

import logging
import subprocess

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)

_LOW_BATTERY_THRESHOLD = 20


class SystemMonitor(FeedMonitor):
    """Monitors macOS system state: idle time and battery level."""

    name = "system"
    interval = 30

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 30)
        self._idle_threshold_seconds = config.get("idle_threshold_minutes", 15) * 60
        self._was_idle = False
        self._low_battery_alerted = False

    def poll(self) -> list[Event]:
        events: list[Event] = []
        try:
            idle_seconds = self._get_idle_seconds()
            battery = self._get_battery_level()
        except Exception as exc:
            log.warning("SystemMonitor poll error: %s", exc)
            return []

        is_idle = idle_seconds >= self._idle_threshold_seconds
        if is_idle and not self._was_idle:
            self._was_idle = True
            events.append(Event(
                type="system.idle",
                source="system",
                payload={"idle_seconds": round(idle_seconds)},
                priority=Priority.LOW,
            ))
        elif not is_idle and self._was_idle:
            self._was_idle = False
            events.append(Event(
                type="system.active",
                source="system",
                payload={"idle_seconds": round(idle_seconds)},
                priority=Priority.NORMAL,
            ))

        if battery is not None and battery <= _LOW_BATTERY_THRESHOLD and not self._low_battery_alerted:
            self._low_battery_alerted = True
            events.append(Event(
                type="system.low_battery",
                source="system",
                payload={"battery_level": battery},
                priority=Priority.HIGH,
            ))
        elif battery is not None and battery > _LOW_BATTERY_THRESHOLD:
            self._low_battery_alerted = False

        return events

    def _get_idle_seconds(self) -> float:
        result = subprocess.run(
            ["ioreg", "-c", "IOHIDSystem"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if "HIDIdleTime" in line:
                ns = int(line.split("=")[-1].strip())
                return ns / 1_000_000_000
        return 0.0

    def _get_battery_level(self) -> int | None:
        result = subprocess.run(
            ["pmset", "-g", "batt"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if "%" in line:
                pct_str = [p for p in line.split() if "%" in p]
                if pct_str:
                    return int(pct_str[0].replace("%", "").replace(";", ""))
        return None


class FocusMonitor(FeedMonitor):
    """Monitors macOS Focus mode status via osascript."""

    name = "focus"
    interval = 30

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 30)
        self._last_mode: str = "unknown"

    def poll(self) -> list[Event]:
        try:
            mode = self._get_focus_mode()
        except Exception as exc:
            log.warning("FocusMonitor poll error: %s", exc)
            return []

        if mode == self._last_mode:
            return []

        previous = self._last_mode
        self._last_mode = mode
        return [Event(
            type="system.focus_changed",
            source="focus",
            payload={"mode": mode, "previous_mode": previous},
            priority=Priority.NORMAL,
        )]

    def _get_focus_mode(self) -> str:
        script = 'tell application "System Events" to get name of current focus mode'
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5,
        )
        mode = result.stdout.strip().lower()
        if not mode or result.returncode != 0:
            return "off"
        return mode.replace(" ", "_")
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_monitor_system.py -v
```
Expected: 9 passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/monitors/builtin/system.py tests/test_monitor_system.py
git commit -m "feat: add SystemMonitor and FocusMonitor for macOS idle/battery/focus"
```

---

## Task 6: CalendarMonitor

**Files:**
- Create: `picoclaw/monitors/builtin/calendar.py`
- Test: `tests/test_monitor_calendar.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_monitor_calendar.py
import pytest
from unittest.mock import patch

from picoclaw.monitors.builtin.calendar import CalendarMonitor


class TestCalendarMonitor:
    def test_init(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15, "interval": 60})
        assert m.name == "calendar"
        assert m.interval == 60

    def test_poll_returns_upcoming_event(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15})
        icalbuddy_output = (
            "Team Standup\n"
            " 09:00 - 09:30 | location: Zoom\n"
            " attendees: Alice, Bob\n"
        )
        with patch.object(m, "_run_icalbuddy", return_value=icalbuddy_output):
            with patch.object(m, "_already_alerted", return_value=False):
                events = m.poll()
        assert len(events) >= 1
        assert events[0].type == "calendar.upcoming"
        assert "Team Standup" in events[0].payload["event_title"]

    def test_poll_deduplicates_alerted_events(self):
        m = CalendarMonitor(config={"lookahead_minutes": 15})
        icalbuddy_output = "Daily Sync\n 10:00 - 10:30\n"
        with patch.object(m, "_run_icalbuddy", return_value=icalbuddy_output):
            with patch.object(m, "_already_alerted", return_value=True):
                events = m.poll()
        assert events == []

    def test_poll_returns_empty_on_no_events(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", return_value=""):
            events = m.poll()
        assert events == []

    def test_poll_handles_icalbuddy_not_installed(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", side_effect=FileNotFoundError("icalbuddy not found")):
            events = m.poll()
        assert events == []

    def test_poll_handles_parse_error(self):
        m = CalendarMonitor(config={})
        with patch.object(m, "_run_icalbuddy", side_effect=Exception("subprocess error")):
            events = m.poll()
        assert events == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_calendar.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement CalendarMonitor**

```python
# picoclaw/monitors/builtin/calendar.py
from __future__ import annotations

import hashlib
import logging
import subprocess
from datetime import datetime, timedelta

from picoclaw.events import Event, Priority
from picoclaw.monitors.base import FeedMonitor

log = logging.getLogger(__name__)


class CalendarMonitor(FeedMonitor):
    """Polls macOS calendar via icalBuddy CLI for upcoming events."""

    name = "calendar"
    interval = 60

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.interval = config.get("interval", 60)
        self._lookahead_minutes = config.get("lookahead_minutes", 15)
        self._alerted: set[str] = set()

    def poll(self) -> list[Event]:
        try:
            output = self._run_icalbuddy()
        except FileNotFoundError:
            log.warning("icalbuddy not installed — calendar monitor inactive. brew install ical-buddy")
            return []
        except Exception as exc:
            log.warning("CalendarMonitor error: %s", exc)
            return []

        if not output.strip():
            return []

        events: list[Event] = []
        for item in self._parse_icalbuddy(output):
            event_key = hashlib.md5(f"{item['title']}{item['start_time']}".encode()).hexdigest()
            if self._already_alerted(event_key):
                continue
            self._alerted.add(event_key)
            events.append(Event(
                type="calendar.upcoming",
                source="calendar",
                payload={
                    "event_title": item["title"],
                    "start_time": item["start_time"],
                    "end_time": item.get("end_time", ""),
                    "location": item.get("location", ""),
                    "attendees": item.get("attendees", ""),
                },
                priority=Priority.NORMAL,
            ))
        return events

    def _already_alerted(self, key: str) -> bool:
        return key in self._alerted

    def _run_icalbuddy(self) -> str:
        now = datetime.now()
        until = now + timedelta(minutes=self._lookahead_minutes)
        result = subprocess.run(
            ["icalBuddy", "-f", "-ea", "eventsFrom:now", f"to:{until.strftime('%Y-%m-%d %H:%M')}"],
            capture_output=True, text=True, timeout=10,
        )
        return result.stdout

    def _parse_icalbuddy(self, output: str) -> list[dict]:
        items = []
        current: dict | None = None
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if not line.startswith(" ") and not line.startswith("\t"):
                if current:
                    items.append(current)
                current = {"title": stripped}
            elif current is not None:
                if "|" in stripped and (":" in stripped or "-" in stripped):
                    time_part = stripped.split("|")[0].strip()
                    if " - " in time_part:
                        parts = time_part.split(" - ")
                        current["start_time"] = parts[0].strip()
                        current["end_time"] = parts[1].strip()
                    else:
                        current["start_time"] = time_part
                if "location:" in stripped.lower():
                    current["location"] = stripped.split(":", 1)[-1].strip()
                if "attendees:" in stripped.lower():
                    current["attendees"] = stripped.split(":", 1)[-1].strip()
        if current:
            items.append(current)
        return items
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_monitor_calendar.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add picoclaw/monitors/builtin/calendar.py tests/test_monitor_calendar.py
git commit -m "feat: add CalendarMonitor for macOS icalBuddy calendar events"
```

---

## Task 7: Monitor Config Loader + CLI Wiring

**Files:**
- Create: `picoclaw/monitors/config.py`
- Modify: `picoclaw/cli/main.py`
- Create: `.picoclaw/monitors.yaml`
- Test: `tests/test_monitor_integration.py`

- [ ] **Step 1: Write integration test**

```python
# tests/test_monitor_integration.py
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from picoclaw.events import Event, EventBus, Priority
from picoclaw.monitors.base import FeedMonitor
from picoclaw.monitors.runner import MonitorRunner
from picoclaw.monitors.config import MonitorConfig, build_monitors_from_config


class TestMonitorConfig:
    def test_load_empty_file(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text("")
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        assert cfg.monitors_config == {}

    def test_load_missing_file(self, tmp_path):
        cfg = MonitorConfig(tmp_path / "monitors.yaml")
        cfg.load()
        assert cfg.monitors_config == {}

    def test_load_rss_config(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: true\n"
            "    interval: 300\n"
            "    feeds:\n"
            "      - url: https://example.com/feed\n"
            "        label: test\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        assert cfg.monitors_config["rss"]["enabled"] is True
        assert cfg.monitors_config["rss"]["interval"] == 300

    def test_build_monitors_rss(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: true\n"
            "    feeds:\n"
            "      - url: https://example.com/feed\n"
            "        label: test\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        monitors = build_monitors_from_config(cfg)
        assert any(m.name == "rss" for m in monitors)

    def test_build_monitors_skips_disabled(self, tmp_path):
        cfg_file = tmp_path / "monitors.yaml"
        cfg_file.write_text(
            "monitors:\n"
            "  rss:\n"
            "    enabled: false\n"
            "    feeds: []\n"
        )
        cfg = MonitorConfig(cfg_file)
        cfg.load()
        monitors = build_monitors_from_config(cfg)
        assert not any(m.name == "rss" for m in monitors)


class TestMonitorRunnerIntegration:
    def test_runner_publishes_events_to_bus(self):
        bus = EventBus()
        runner = MonitorRunner(event_bus=bus)

        class SimpleMonitor(FeedMonitor):
            name = "simple"
            interval = 1
            def __init__(self):
                super().__init__(config={})
            def poll(self):
                return [Event(type="simple.event", source="simple", payload={})]

        m = SimpleMonitor()
        runner.register(m)
        runner._poll_monitor(m)
        events = bus.drain()
        assert len(events) == 1
        assert events[0].type == "simple.event"
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_monitor_integration.py -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'picoclaw.monitors.config'`

- [ ] **Step 3: Implement MonitorConfig**

```python
# picoclaw/monitors/config.py
from __future__ import annotations

import logging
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
        import os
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
```

- [ ] **Step 4: Run integration tests to verify they pass**

```
pytest tests/test_monitor_integration.py -v
```
Expected: 6 passed

- [ ] **Step 5: Wire MonitorRunner into cli/main.py**

In `picoclaw/cli/main.py`, add the following imports after the existing Phase 1 imports:

```python
from picoclaw.monitors.runner import MonitorRunner
from picoclaw.monitors.config import MonitorConfig, build_monitors_from_config
```

Then, after `standing_order_mgr.wire_event_orders(event_bus, ...)` and before the tools/router section, add:

```python
    monitor_config = MonitorConfig(bootstrap_dir / "monitors.yaml")
    monitor_config.load()
    monitor_runner = MonitorRunner(event_bus=event_bus)
    for monitor in build_monitors_from_config(monitor_config):
        monitor_runner.register(monitor)
```

In the service start section alongside `heartbeat_service.start()`:

```python
    monitor_runner.start()
```

In the finally/shutdown block alongside `heartbeat_service.stop()`:

```python
        monitor_runner.stop()
```

- [ ] **Step 6: Create example monitors.yaml**

```yaml
# .picoclaw/monitors.yaml
monitors:
  rss:
    enabled: false
    interval: 600
    feeds:
      - url: "https://news.ycombinator.com/rss"
        label: "hacker-news"
      - url: "https://feeds.feedburner.com/oreilly/radar"
        label: "oreilly-radar"

  github:
    enabled: false
    interval: 120
    token_env: "GITHUB_TOKEN"
    watch: [ci_failed, pr_review_requested, mention]

  git_local:
    enabled: true
    interval: 300
    repos: []
    stale_threshold_minutes: 60

  system:
    enabled: true
    interval: 30
    idle_threshold_minutes: 15

  focus:
    enabled: true
    interval: 30

  calendar:
    enabled: false
    interval: 60
    lookahead_minutes: 15
    source: icalbuddy
```

Write this to `.picoclaw/monitors.yaml`.

- [ ] **Step 7: Run all tests**

```
pytest tests/ -q --ignore=tests/test_cli_channel.py
```
Expected: All tests pass

- [ ] **Step 8: Check lints**

```
ruff check picoclaw/monitors/ picoclaw/cli/main.py
```
Expected: All checks passed

- [ ] **Step 9: Commit**

```bash
git add picoclaw/monitors/config.py picoclaw/cli/main.py .picoclaw/monitors.yaml tests/test_monitor_integration.py
git commit -m "feat: wire MonitorRunner into CLI startup with monitors.yaml config"
```

---

## Summary

| Task | Component | New Files | Tests |
|---|---|---|---|
| 1 | FeedMonitor base + MonitorRunner | `monitors/base.py`, `monitors/runner.py` | 13 |
| 2 | RSSMonitor | `monitors/builtin/rss.py` | 6 |
| 3 | GitHubMonitor | `monitors/builtin/github.py` | 5 |
| 4 | GitLocalMonitor | `monitors/builtin/git_local.py` | 6 |
| 5 | SystemMonitor + FocusMonitor | `monitors/builtin/system.py` | 9 |
| 6 | CalendarMonitor | `monitors/builtin/calendar.py` | 6 |
| 7 | Config loader + CLI wiring | `monitors/config.py`, `cli/main.py` | 6 |
| **Total** | | **10 new files, 1 modified** | **51 tests** |
