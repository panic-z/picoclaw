# Workspace Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `workspace` tool that lets the agent read, write, and patch its own bootstrap files, skills, and HEARTBEAT.md with hot-reload on every turn.

**Architecture:** Single `WorkspaceController` class in `picoclaw/tools/builtin/workspace.py`, wired at startup via `init_workspace()`. Actions dispatch to atomic file writes followed by `bootstrap_loader.reload()` and `skills_manager.discover()`. All writes are sandboxed to `bootstrap_dir` and `global_skills_dir`; HEARTBEAT.md is the only permitted path outside those directories, delegated to `HeartbeatService`.

**Tech Stack:** Python stdlib (`pathlib`, `threading`), existing `BootstrapLoader`, `SkillsManager`, `HeartbeatService`, `@tool` decorator pattern matching `scheduling.py`.

---
## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `picoclaw/tools/builtin/workspace.py` | **Create** | `WorkspaceController`, `init_workspace()`, `workspace` tool, `_patch_section()` helper |
| `picoclaw/tools/builtin/__init__.py` | **Modify** | Add `from . import workspace` and `"workspace"` to `__all__` |
| `picoclaw/tools/registry.py` | **Modify** | Add `workspace_mod` to `_collect_builtin_tools()` module list |
| `picoclaw/cli/main.py` | **Modify** | Call `init_workspace()` alongside `init_scheduling()` before `discover_tools()` |
| `tests/test_workspace_tool.py` | **Create** | Full test suite (controller, section patch, path safety, hot-reload, registration) |

---

## Task 1: Section-patch algorithm + path safety helpers

**Files:**
- Create: `picoclaw/tools/builtin/workspace.py` (initial skeleton)
- Test: `tests/test_workspace_tool.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_workspace_tool.py
import pytest
from pathlib import Path

def test_patch_section_replaces_existing():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\n## Prefs\n\nold text\n\n## Other\n\nother content"
    result = _patch_section(content, "Prefs", "new text")
    assert "new text" in result
    assert "old text" not in result
    assert "## Other" in result

def test_patch_section_appends_when_missing():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\nsome content"
    result = _patch_section(content, "NewSection", "added body")
    assert "## NewSection" in result
    assert "added body" in result
    assert "some content" in result

def test_patch_section_heading_at_eof():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\n## Last\n\nold"
    result = _patch_section(content, "Last", "new")
    assert "new" in result
    assert "old" not in result

def test_resolve_path_rejects_traversal(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, skills_dir)
    result = ctrl.dispatch("read", {"file": "../../../etc/passwd"})
    assert "error" in result.lower()

def test_resolve_path_rejects_absolute(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, skills_dir)
    result = ctrl.dispatch("read", {"file": "/etc/passwd"})
    assert "error" in result.lower()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /path/to/picoclaw
.venv/bin/pytest tests/test_workspace_tool.py -v
```
Expected: ImportError or similar — `workspace` module does not exist yet.

- [ ] **Step 3: Create workspace.py with helpers only**

```python
# picoclaw/tools/builtin/workspace.py
"""Workspace tool — lets the agent read and edit its own bootstrap files and skills."""

from __future__ import annotations
import re
from pathlib import Path
from typing import TYPE_CHECKING

from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel

if TYPE_CHECKING:
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.skills.discovery import SkillsManager
    from picoclaw.scheduling.heartbeat import HeartbeatService

_controller: "WorkspaceController | None" = None

BOOTSTRAP_FILES = {
    "IDENTITY.md", "SOUL.md", "TOOLS.md",
    "MEMORY.md", "BOOTSTRAP.md", "USER.md",
}


def _patch_section(content: str, heading: str, new_body: str) -> str:
    """Replace the body of '## heading' in content, or append it."""
    lines = content.splitlines()
    target = f"## {heading}"
    start = None
    for i, line in enumerate(lines):
        if line.strip().lower() == target.lower():
            start = i
            break
    if start is None:
        sep = "\n" if content.endswith("\n") else "\n\n"
        return content + sep + f"## {heading}\n\n{new_body}"
    # find end: next ## heading or EOF
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    new_lines = lines[:start] + [f"## {heading}", "", new_body] + [""] + lines[end:]
    return "\n".join(new_lines)


class WorkspaceController:
    def __init__(
        self,
        bootstrap_loader: "BootstrapLoader | None",
        skills_manager: "SkillsManager | None",
        heartbeat_service: "HeartbeatService | None",
        bootstrap_dir: Path,
        global_skills_dir: Path,
    ):
        self._loader = bootstrap_loader
        self._skills = skills_manager
        self._hb = heartbeat_service
        self._bootstrap_dir = bootstrap_dir
        self._skills_dir = global_skills_dir
        self._heartbeat_path = bootstrap_dir.parent / "HEARTBEAT.md"

    def _resolve(self, file: str, agent_id: str | None) -> tuple[Path, bool] | str:
        """Resolve file to absolute Path. Returns (path, is_heartbeat) or error string."""
        if ".." in file:
            return f"error: path '{file}' escapes the workspace boundary"
        if file.startswith("/"):
            return f"error: absolute paths are not allowed; use a filename like 'IDENTITY.md'"

        if file == "HEARTBEAT.md":
            return (self._heartbeat_path, True)

        if file in BOOTSTRAP_FILES:
            if agent_id:
                path = self._bootstrap_dir / "agents" / agent_id / file
            else:
                path = self._bootstrap_dir / file
        elif file.startswith("skills/"):
            parts = file.split("/")
            if len(parts) != 3 or parts[2] != "SKILL.md":
                return f"error: skill path must be 'skills/<name>/SKILL.md'"
            skill_name = parts[1]
            if agent_id:
                path = self._bootstrap_dir / "agents" / agent_id / "skills" / skill_name / "SKILL.md"
            else:
                path = self._skills_dir / skill_name / "SKILL.md"
        else:
            return f"error: '{file}' is not a managed workspace file. Use one of: {', '.join(sorted(BOOTSTRAP_FILES))}, HEARTBEAT.md, or skills/<name>/SKILL.md"

        # Post-resolution confinement check (defence-in-depth)
        resolved_abs = path.resolve()
        in_bootstrap = resolved_abs.is_relative_to(self._bootstrap_dir.resolve())
        in_skills = resolved_abs.is_relative_to(self._skills_dir.resolve())
        if not in_bootstrap and not in_skills:
            return f"error: path '{file}' escapes the workspace boundary"
        return (path, False)

    def dispatch(self, action: str, params: dict) -> str:
        handler = {
            "list": self._list,
            "read": self._read,
            "write": self._write,
            "patch_section": self._patch_section_action,
            "append": self._append,
            "delete": self._delete,
            "reload": self._reload,
        }.get(action)
        if handler is None:
            return f"error: unknown action '{action}'. Valid: list, read, write, patch_section, append, delete, reload"
        try:
            return handler(params)
        except Exception as e:
            return f"error: {e}"

    def _reload(self, params: dict) -> str:
        if self._loader:
            self._loader.reload()
        if self._skills:
            self._skills.discover()
        return "Workspace reloaded."

    def _hot_reload(self) -> None:
        if self._loader:
            self._loader.reload()
        if self._skills:
            self._skills.discover()
```

- [ ] **Step 4: Run tests to verify path safety tests pass**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_resolve_path_rejects_traversal tests/test_workspace_tool.py::test_resolve_path_rejects_absolute tests/test_workspace_tool.py::test_patch_section_replaces_existing tests/test_workspace_tool.py::test_patch_section_appends_when_missing tests/test_workspace_tool.py::test_patch_section_heading_at_eof -v
```
Expected: all 5 PASS.

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/workspace.py tests/test_workspace_tool.py
git commit -m "feat: workspace tool skeleton with _patch_section and path safety"
```

---

## Task 2: `read` and `list` actions

**Files:**
- Modify: `picoclaw/tools/builtin/workspace.py`
- Modify: `tests/test_workspace_tool.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_read_existing_bootstrap_file(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "IDENTITY.md").write_text("You are PicoClaw.")
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "IDENTITY.md"})
    assert "You are PicoClaw." in result

def test_read_heartbeat_delegates_to_service(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    from unittest.mock import MagicMock
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    hb = MagicMock()
    hb.get_status.return_value = {"instruction": "Be helpful."}
    ctrl = WorkspaceController(None, None, hb, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "HEARTBEAT.md"})
    assert "Be helpful." in result
    hb.get_status.assert_called_once()

def test_read_missing_file_returns_not_exists(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "SOUL.md"})
    assert "does not exist" in result

def test_list_shows_existing_and_missing(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "IDENTITY.md").write_text("x")
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("list", {})
    assert "[exists] IDENTITY.md" in result
    assert "[missing] SOUL.md" in result
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_read_existing_bootstrap_file tests/test_workspace_tool.py::test_read_missing_file_returns_not_exists tests/test_workspace_tool.py::test_list_shows_existing_and_missing -v
```
Expected: FAIL — `_read` and `_list` not yet implemented.

- [ ] **Step 3: Implement `_read` and `_list`**

Add to `WorkspaceController` in `workspace.py`:

```python
    def _read(self, params: dict) -> str:
        file = params.get("file")
        if not file:
            return "error: 'file' is required"
        agent_id = params.get("agent_id")
        resolved = self._resolve(file, agent_id)
        if isinstance(resolved, str):
            return resolved
        path, is_heartbeat = resolved
        if is_heartbeat:
            if self._hb:
                return self._hb.get_status().get("instruction", "(empty)")
            return path.read_text(encoding="utf-8") if path.exists() else "(file does not exist yet)"
        if not path.exists():
            return f"(file does not exist yet: {path})"
        return path.read_text(encoding="utf-8")

    def _list(self, params: dict) -> str:
        agent_id = params.get("agent_id")
        lines = ["=== Global Bootstrap ==="]
        for name in sorted(BOOTSTRAP_FILES):
            p = self._bootstrap_dir / name
            lines.append(f"  {'[exists]' if p.exists() else '[missing]'} {name}")

        lines.append("\n=== Global Skills ===")
        if self._skills_dir.exists():
            skills = [d.name for d in self._skills_dir.iterdir() if d.is_dir() and (d / "SKILL.md").exists()]
            for s in sorted(skills):
                lines.append(f"  [exists] skills/{s}/SKILL.md")
        if not any("exists" in l for l in lines[-5:]):
            lines.append("  (none)")

        hb = self._heartbeat_path
        lines.append("\n=== HEARTBEAT.md ===")
        lines.append(f"  {'[exists]' if hb.exists() else '[missing]'} HEARTBEAT.md")

        if agent_id:
            agent_dir = self._bootstrap_dir / "agents" / agent_id
            lines.append(f"\n=== Agent: {agent_id} ===")
            for name in sorted(BOOTSTRAP_FILES):
                p = agent_dir / name
                if p.exists():
                    lines.append(f"  [exists] {name} (override)")
            agent_skills = agent_dir / "skills"
            if agent_skills.exists():
                for d in sorted(agent_skills.iterdir()):
                    if d.is_dir() and (d / "SKILL.md").exists():
                        lines.append(f"  [exists] skills/{d.name}/SKILL.md")

        return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/pytest tests/test_workspace_tool.py -v
```
Expected: all tests so far PASS.

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/workspace.py tests/test_workspace_tool.py
git commit -m "feat: workspace tool read and list actions"
```

---

## Task 3: `write`, `append`, `patch_section`, `delete` actions + hot-reload

**Files:**
- Modify: `picoclaw/tools/builtin/workspace.py`
- Modify: `tests/test_workspace_tool.py`

- [ ] **Step 1: Write the failing tests**

```python
from unittest.mock import MagicMock

def test_write_creates_file_atomically(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    loader = MagicMock()
    skills = MagicMock()
    ctrl = WorkspaceController(loader, skills, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("write", {"file": "IDENTITY.md", "content": "You are PicoClaw."})
    assert "written" in result.lower() or "success" in result.lower()
    assert (bootstrap_dir / "IDENTITY.md").read_text() == "You are PicoClaw."
    loader.reload.assert_called_once()
    skills.discover.assert_called_once()

def test_write_per_agent(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("write", {"file": "SOUL.md", "content": "Friendly tone.", "agent_id": "bot1"})
    expected = bootstrap_dir / "agents" / "bot1" / "SOUL.md"
    assert expected.read_text() == "Friendly tone."

def test_append_adds_to_existing(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "USER.md").write_text("Name: Alice\n")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("append", {"file": "USER.md", "content": "Timezone: UTC"})
    content = (bootstrap_dir / "USER.md").read_text()
    assert "Name: Alice" in content
    assert "Timezone: UTC" in content

def test_patch_section_action(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "USER.md").write_text("# User\n\n## Prefs\n\nold\n\n## Other\n\nkeep")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("patch_section", {"file": "USER.md", "heading": "Prefs", "content": "new"})
    content = (bootstrap_dir / "USER.md").read_text()
    assert "new" in content
    assert "old" not in content
    assert "keep" in content

def test_delete_removes_file(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    p = bootstrap_dir / "MEMORY.md"
    p.write_text("stuff")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("delete", {"file": "MEMORY.md"})
    assert not p.exists()

def test_delete_skill_removes_dir_if_empty(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    skill_dir = skills_dir / "my-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("skill content")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, skills_dir)
    ctrl.dispatch("delete", {"file": "skills/my-skill/SKILL.md"})
    assert not skill_dir.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_write_creates_file_atomically tests/test_workspace_tool.py::test_write_per_agent tests/test_workspace_tool.py::test_append_adds_to_existing tests/test_workspace_tool.py::test_patch_section_action tests/test_workspace_tool.py::test_delete_removes_file tests/test_workspace_tool.py::test_delete_skill_removes_dir_if_empty -v
```
Expected: FAIL — actions not yet implemented.

- [ ] **Step 3: Implement mutating actions**

Add to `WorkspaceController`:

```python
    def _atomic_write(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)

    def _write(self, params: dict) -> str:
        file = params.get("file")
        content = params.get("content")
        if not file:
            return "error: 'file' is required"
        if content is None:
            return "error: 'content' is required"
        agent_id = params.get("agent_id")
        resolved = self._resolve(file, agent_id)
        if isinstance(resolved, str):
            return resolved
        path, is_heartbeat = resolved
        if is_heartbeat:
            if self._hb:
                self._hb.set_instruction(content)
                return "HEARTBEAT.md updated."
            return "error: HeartbeatService not available"
        self._atomic_write(path, content)
        self._hot_reload()
        return f"Written: {path.name}"

    def _append(self, params: dict) -> str:
        file = params.get("file")
        content = params.get("content")
        if not file:
            return "error: 'file' is required"
        if content is None:
            return "error: 'content' is required"
        agent_id = params.get("agent_id")
        resolved = self._resolve(file, agent_id)
        if isinstance(resolved, str):
            return resolved
        path, is_heartbeat = resolved
        if is_heartbeat:
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            merged = current.rstrip() + "\n\n" + content
            if self._hb:
                self._hb.set_instruction(merged)
                return "HEARTBEAT.md appended."
            return "error: HeartbeatService not available"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        merged = existing.rstrip() + "\n\n" + content
        self._atomic_write(path, merged)
        self._hot_reload()
        return f"Appended to: {path.name}"

    def _patch_section_action(self, params: dict) -> str:
        file = params.get("file")
        heading = params.get("heading")
        content = params.get("content")
        if not file:
            return "error: 'file' is required"
        if not heading:
            return "error: 'heading' is required"
        if content is None:
            return "error: 'content' is required"
        agent_id = params.get("agent_id")
        resolved = self._resolve(file, agent_id)
        if isinstance(resolved, str):
            return resolved
        path, is_heartbeat = resolved
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        patched = _patch_section(existing, heading, content)
        if is_heartbeat:
            if self._hb:
                self._hb.set_instruction(patched)
                return f"HEARTBEAT.md section '{heading}' patched."
            return "error: HeartbeatService not available"
        self._atomic_write(path, patched)
        self._hot_reload()
        added = "added" if f"## {heading}" not in existing else "updated"
        return f"Section '{heading}' {added} in {path.name}"

    def _delete(self, params: dict) -> str:
        file = params.get("file")
        if not file:
            return "error: 'file' is required"
        if file == "HEARTBEAT.md":
            return "error: HEARTBEAT.md cannot be deleted"
        agent_id = params.get("agent_id")
        resolved = self._resolve(file, agent_id)
        if isinstance(resolved, str):
            return resolved
        path, _ = resolved
        if not path.exists():
            return f"warning: {path.name} does not exist, nothing deleted"
        path.unlink()
        # Remove empty parent dir (for skills)
        try:
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError:
            pass
        self._hot_reload()
        return f"Deleted: {path.name}"
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/pytest tests/test_workspace_tool.py -v
```
Expected: all tests PASS.

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/workspace.py tests/test_workspace_tool.py
git commit -m "feat: workspace tool write/append/patch_section/delete actions"
```

---

## Task 4: `@tool` entry point, `init_workspace()`, LLM description

**Files:**
- Modify: `picoclaw/tools/builtin/workspace.py`
- Modify: `tests/test_workspace_tool.py`

- [ ] **Step 1: Write the failing test**

```python
def test_workspace_tool_returns_error_when_uninitialised():
    import importlib
    import picoclaw.tools.builtin.workspace as ws
    ws._controller = None
    result = ws.workspace("list", {})
    assert "not initialized" in result.lower()
```

- [ ] **Step 2: Run test to verify it fails**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_workspace_tool_returns_error_when_uninitialised -v
```
Expected: ImportError or AttributeError — `workspace` function not defined yet.

- [ ] **Step 3: Add `init_workspace()`, description, and `@tool` function**

Append to `workspace.py`:

```python
def init_workspace(
    bootstrap_loader: "BootstrapLoader",
    skills_manager: "SkillsManager",
    heartbeat_service: "HeartbeatService",
    bootstrap_dir: Path,
    global_skills_dir: Path,
) -> None:
    """Wire live instances into the workspace tool. Call at startup."""
    global _controller
    _controller = WorkspaceController(
        bootstrap_loader, skills_manager, heartbeat_service,
        bootstrap_dir, global_skills_dir,
    )


_WORKSPACE_DESCRIPTION = """\
Read and edit your own identity, personality, and knowledge files.
Changes take effect on the next turn automatically (hot-reload).

Files you can manage:
  IDENTITY.md    — who you are and what you do (always injected, layer 1)
  SOUL.md        — personality and tone (layer 2)
  TOOLS.md       — tool usage guidance (always injected, layer 3)
  MEMORY.md      — long-term facts to always remember (layer 5)
  BOOTSTRAP.md   — general domain knowledge (layer 6)
  USER.md        — facts about the user (layer 6)
  HEARTBEAT.md   — instruction sent to you every heartbeat tick
  skills/<name>/SKILL.md  — a named skill injected into your system prompt

Actions:
  list           — show all files and whether they exist (optional: agent_id)
  read           — read a file's current content
  write          — replace a file's full content (creates if missing)
  patch_section  — update a specific ## Heading section in a file
  append         — add content to the end of a file
  delete         — remove a file
  reload         — manually flush all caches (called automatically after writes)

Scope:
  Omit agent_id  → global files shared by all agents
  agent_id=<id>  → per-agent override (takes precedence over global)

Examples:
  workspace("write", {"file": "IDENTITY.md", "content": "You are PicoClaw..."})
  workspace("patch_section", {"file": "USER.md", "heading": "Preferences", "content": "Prefers concise answers."})
  workspace("append", {"file": "USER.md", "content": "Timezone: Asia/Shanghai"})
  workspace("write", {"file": "skills/python-debug/SKILL.md", "content": "# Python Debug\\n..."})
"""


@tool(safety=SafetyLevel.MODERATE)
def workspace(action: str, params: dict | None = None) -> str:
    """Read and edit your own identity, personality, and knowledge files."""
    if _controller is None:
        return "Error: Workspace tool not initialized. Call init_workspace() at startup."
    return _controller.dispatch(action, params or {})


workspace._description = _WORKSPACE_DESCRIPTION
```

- [ ] **Step 4: Run all tests to verify they pass**

```bash
.venv/bin/pytest tests/test_workspace_tool.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/workspace.py tests/test_workspace_tool.py
git commit -m "feat: workspace tool @tool entry point and init_workspace"
```

---

## Task 5: Wire into `__init__.py`, `registry.py`, and `cli/main.py`

**Files:**
- Modify: `picoclaw/tools/builtin/__init__.py`
- Modify: `picoclaw/tools/registry.py`
- Modify: `picoclaw/cli/main.py`
- Modify: `tests/test_workspace_tool.py`

- [ ] **Step 1: Write the failing registration test**

```python
def test_workspace_tool_in_registry():
    import picoclaw.tools.registry as reg
    from picoclaw.tools.registry import discover_tools, get_all_tools
    reg._BUILTIN_TOOLS = []  # ensure fresh scan
    discover_tools(force=True)
    names = [t.name for t in get_all_tools()]
    assert "workspace" in names
```

- [ ] **Step 2: Run test to verify it fails**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_workspace_tool_in_registry -v
```
Expected: FAIL — `workspace` not in registry.

- [ ] **Step 3: Update `__init__.py`**

```python
# picoclaw/tools/builtin/__init__.py
from . import files
from . import shell
from . import web
from . import scheduling
from . import workspace

__all__ = ["shell", "files", "web", "scheduling", "workspace"]
```

- [ ] **Step 4: Update `registry.py`**

In `_collect_builtin_tools()`, add:

```python
from picoclaw.tools.builtin import workspace as workspace_mod
# add workspace_mod to the for mod in [...] list
for mod in [shell_mod, files_mod, web_mod, scheduling_mod, workspace_mod]:
```

- [ ] **Step 5: Update `cli/main.py`**

After the `init_scheduling(...)` call (around line 185), add:

```python
from picoclaw.tools.builtin.workspace import init_workspace
init_workspace(
    bootstrap_loader=bootstrap_loader,
    skills_manager=skills_manager,
    heartbeat_service=heartbeat_service,
    bootstrap_dir=bootstrap_dir,
    global_skills_dir=Path(config.skills_dirs[0]),
)
```

- [ ] **Step 6: Run registration test to verify it passes**

```bash
.venv/bin/pytest tests/test_workspace_tool.py::test_workspace_tool_in_registry -v
```
Expected: PASS.

- [ ] **Step 7: Run full test suite**

```bash
.venv/bin/pytest tests/ -v --ignore=tests/test_cli_channel.py
```
Expected: all pass (excluding the pre-existing `test_cli_channel.py` failure).

- [ ] **Step 8: Commit**

```bash
git add picoclaw/tools/builtin/__init__.py picoclaw/tools/registry.py picoclaw/cli/main.py tests/test_workspace_tool.py
git commit -m "feat: wire workspace tool into registry and startup"
```

---

## Task 6: Smoke test end-to-end

**Files:**
- No code changes — manual verification only.

- [ ] **Step 1: Create `.picoclaw/bootstrap/` directory**

```bash
mkdir -p .picoclaw/bootstrap
```

- [ ] **Step 2: Start the gateway**

```bash
make serve
```

- [ ] **Step 3: Connect TUI**

In a second terminal:
```bash
make tui
```

- [ ] **Step 4: Ask the agent to write its IDENTITY.md**

```
You: Write an IDENTITY.md for yourself. You are PicoClaw, a personal AI assistant. Be concise.
```

Expected: agent calls `workspace("write", {"file": "IDENTITY.md", "content": "..."})` and confirms. File appears at `.picoclaw/bootstrap/IDENTITY.md`.

- [ ] **Step 5: Verify hot-reload**

```
You: What does your IDENTITY.md say?
```

Expected: agent reads and recites the content it just wrote. Content should also appear in its next system prompt automatically.

- [ ] **Step 6: Final commit**

```bash
git add -u
git commit -m "feat: workspace tool complete"
```

