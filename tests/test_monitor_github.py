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
            resp.status_code = 200
            resp.json.return_value = [notification]
            resp.headers = {"Last-Modified": "Wed, 26 Mar 2026 12:00:00 GMT"}
            mock_req.get.return_value = resp
            events = m.poll()

        assert any(e.type == "github.ci_activity" for e in events)
        ev = next(e for e in events if e.type == "github.ci_activity")
        assert ev.payload["repo"] == "owner/repo"
        assert ev.payload["reason"] == "ci_activity"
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
