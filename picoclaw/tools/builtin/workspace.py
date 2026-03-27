"""Workspace tool — lets the agent read and edit its own bootstrap files and skills."""

from __future__ import annotations
from pathlib import Path
from typing import TYPE_CHECKING

from picoclaw.tools.decorator import tool  # noqa: F401
from picoclaw.tools.base import SafetyLevel  # noqa: F401

if TYPE_CHECKING:
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.skills.discovery import SkillsManager
    from picoclaw.scheduling.heartbeat import HeartbeatService

_controller: "WorkspaceController | None" = None

BOOTSTRAP_FILES = frozenset({
    "IDENTITY.md", "SOUL.md", "TOOLS.md",
    "MEMORY.md", "BOOTSTRAP.md", "USER.md",
})


def _patch_section(content: str, heading: str, new_body: str) -> str:
    """Replace the body of '## heading' in content, or append it."""
    had_trailing_newline = content.endswith("\n")
    lines = content.splitlines()
    target = f"## {heading}"
    start = None
    for i, line in enumerate(lines):
        if line.strip().lower() == target.lower():
            start = i
            break
    if start is None:
        if not content.strip():
            return f"## {heading}\n\n{new_body.strip()}\n"
        sep = "\n" if had_trailing_newline else "\n\n"
        result = content + sep + f"## {heading}\n\n{new_body.strip()}"
        if had_trailing_newline:
            result += "\n"
        return result
    # find end: next ## heading or EOF
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    body_line = new_body.strip()
    new_lines = lines[:start] + [f"## {heading}", "", body_line] + ([""] if end < len(lines) else []) + lines[end:]
    result = "\n".join(new_lines)
    if had_trailing_newline:
        result += "\n"
    return result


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
            return "error: absolute paths are not allowed; use a filename like 'IDENTITY.md'"
        if agent_id is not None:
            if "/" in agent_id or ".." in agent_id:
                return f"error: agent_id '{agent_id}' must not contain '/' or '..'"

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
                return "error: skill path must be 'skills/<name>/SKILL.md'"
            skill_name = parts[1]
            if not skill_name:
                return "error: skill name cannot be empty in 'skills/<name>/SKILL.md'"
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
        self._hot_reload()
        return "Workspace reloaded."

    def _hot_reload(self) -> None:
        if self._loader:
            self._loader.reload()
        if self._skills:
            self._skills.discover()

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
            return f"(file does not exist yet: {path.name})"
        return path.read_text(encoding="utf-8")

    def _list(self, params: dict) -> str:
        agent_id = params.get("agent_id")
        lines = ["=== Global Bootstrap ==="]
        for name in sorted(BOOTSTRAP_FILES):
            p = self._bootstrap_dir / name
            lines.append(f"  {'[exists]' if p.exists() else '[missing]'} {name}")

        lines.append("\n=== Global Skills ===")
        skills_found = False
        if self._skills_dir.exists():
            for d in sorted(self._skills_dir.iterdir()):
                if d.is_dir() and (d / "SKILL.md").exists():
                    lines.append(f"  [exists] skills/{d.name}/SKILL.md")
                    skills_found = True
        if not skills_found:
            lines.append("  (none)")

        hb = self._heartbeat_path
        lines.append("\n=== HEARTBEAT.md ===")
        lines.append(f"  {'[exists]' if hb.exists() else '[missing]'} HEARTBEAT.md")

        if agent_id:
            if "/" in agent_id or ".." in agent_id:
                return f"error: agent_id '{agent_id}' must not contain '/' or '..'"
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
                self._hot_reload()
                return "HEARTBEAT.md updated."
            return "error: HeartbeatService not available"
        self._atomic_write(path, content)
        self._hot_reload()
        label = str(path.relative_to(self._bootstrap_dir)) if path.is_relative_to(self._bootstrap_dir) else str(path.relative_to(self._skills_dir))
        return f"Written: {label}"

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
            if self._hb:
                current = self._hb.get_status().get("instruction", "")
                merged = (current.rstrip() + "\n\n" + content) if current.strip() else content
                self._hb.set_instruction(merged)
                self._hot_reload()
                return "HEARTBEAT.md appended."
            return "error: HeartbeatService not available"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        merged = (existing.rstrip() + "\n\n" + content) if existing.strip() else content
        self._atomic_write(path, merged)
        self._hot_reload()
        label = str(path.relative_to(self._bootstrap_dir)) if path.is_relative_to(self._bootstrap_dir) else str(path.relative_to(self._skills_dir))
        return f"Appended to: {label}"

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
        if is_heartbeat:
            existing = self._hb.get_status().get("instruction", "") if self._hb else (
                path.read_text(encoding="utf-8") if path.exists() else ""
            )
        else:
            existing = path.read_text(encoding="utf-8") if path.exists() else ""
        patched = _patch_section(existing, heading, content)
        if is_heartbeat:
            if self._hb:
                self._hb.set_instruction(patched)
                self._hot_reload()
                return f"HEARTBEAT.md section '{heading}' patched."
            return "error: HeartbeatService not available"
        self._atomic_write(path, patched)
        self._hot_reload()
        target_lower = f"## {heading}".lower()
        added = "added" if not any(l.strip().lower() == target_lower for l in existing.splitlines()) else "updated"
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
        try:
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError:
            pass
        self._hot_reload()
        label = str(path.relative_to(self._bootstrap_dir)) if path.is_relative_to(self._bootstrap_dir) else str(path.relative_to(self._skills_dir))
        return f"Deleted: {label}"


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
  Omit agent_id  -> global files shared by all agents
  agent_id=<id>  -> per-agent override (takes precedence over global)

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
        return "error: Workspace tool not initialized. Call init_workspace() at startup."
    return _controller.dispatch(action, params or {})


workspace._description = _WORKSPACE_DESCRIPTION
