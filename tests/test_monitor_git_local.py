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
