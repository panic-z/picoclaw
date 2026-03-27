# Workspace Tool Design

**Date:** 2026-03-25
**Status:** Approved
**Feature:** Self-editing workspace — agent can read and update its own bootstrap files, skills, and heartbeat instruction

---

## Overview

The `workspace` tool gives the running agent self-aware read/write access to its own configuration files: the bootstrap identity stack (`IDENTITY.md`, `SOUL.md`, `TOOLS.md`, `MEMORY.md`, `BOOTSTRAP.md`, `USER.md`), skills (`SKILL.md` files), and `HEARTBEAT.md`. Changes are written to disk atomically and take effect on the **next turn** via hot-reload — no restart required.

---

## Goals

- Agent can read, create, update, and delete any bootstrap file at global or per-agent scope.
- Agent can create/edit skills under `.picoclaw/skills/` (global) or `.picoclaw/bootstrap/agents/<id>/skills/` (per-agent).
- Agent can update its heartbeat instruction through `HeartbeatService`.
- All writes are atomic and immediately invalidate the `BootstrapLoader` and `SkillsManager` caches.
- No file outside `.picoclaw/` can be touched — path traversal is rejected.

---

## Non-Goals

- The tool does not expose arbitrary filesystem access; `files.py` already exists for that.
- No versioning or rollback of workspace files in this iteration.
- No diff/merge conflict resolution.

---

## Architecture

### New file: `picoclaw/tools/builtin/workspace.py`

Contains:
- `WorkspaceController` — dispatches actions, holds `bootstrap_dir: Path`, `global_skills_dir: Path`, `BootstrapLoader`, `SkillsManager`, and `HeartbeatService`.
- `init_workspace(bootstrap_loader, skills_manager, heartbeat_service, bootstrap_dir, global_skills_dir)` — wires live instances into the module-level `_controller`.
- `workspace(action, params)` — the `@tool`-decorated entry point, `SafetyLevel.MODERATE`.

### Wiring

Also add to `init_workspace()` call in `picoclaw/cli/main.py`:
```python
init_workspace(
    bootstrap_loader=bootstrap_loader,
    skills_manager=skills_manager,
    heartbeat_service=heartbeat_service,
    bootstrap_dir=bootstrap_dir,                    # Path(config.bootstrap_dir)
    global_skills_dir=Path(config.skills_dirs[0]), # first configured skills dir
)
```

### Registration

`picoclaw/tools/builtin/__init__.py` adds `from . import workspace` and `"workspace"` to `__all__`.

`picoclaw/tools/registry.py` adds `workspace_mod` to the builtin tool scan.

---

## Managed File Paths

`bootstrap_dir` = `Config.bootstrap_dir` = `.picoclaw/bootstrap` (an absolute `Path`).
`global_skills_dir` = first entry of `Config.skills_dirs` = `.picoclaw/skills` (a separate `Path`).
`heartbeat_path` = `.picoclaw/HEARTBEAT.md` (the parent of `bootstrap_dir`).

```
.picoclaw/bootstrap/              ← bootstrap_dir
  IDENTITY.md                     ← global bootstrap files
  SOUL.md
  TOOLS.md
  MEMORY.md
  BOOTSTRAP.md
  USER.md
  agents/<agent_id>/              ← per-agent overrides (any of the above)
    IDENTITY.md
    ...
    skills/<skill-name>/
      SKILL.md                    ← per-agent skills

.picoclaw/skills/                 ← global_skills_dir (config.skills_dirs[0])
  <skill-name>/
    SKILL.md

.picoclaw/HEARTBEAT.md            ← bootstrap_dir.parent / "HEARTBEAT.md"
```

`init_workspace()` receives `bootstrap_dir: Path` and `global_skills_dir: Path` (the first entry of `config.skills_dirs`) separately to avoid ambiguity.

---

## Tool Interface

```
workspace(action: str, params: dict) -> str
```

### Actions

| Action | Required params | Optional params | Description |
|--------|-----------------|-----------------|-------------|
| `list` | — | `agent_id` | List all managed files; show which exist on disk and their scope. |
| `read` | `file` | `agent_id` | Read a bootstrap file or HEARTBEAT.md. `file` is one of the known filenames or a skill path like `skills/my-skill/SKILL.md`. |
| `write` | `file`, `content` | `agent_id` | Atomically replace entire file. Creates parent dirs. |
| `patch_section` | `file`, `heading`, `content` | `agent_id` | Replace the body of `## heading` in the file. Appends section if not found. |
| `append` | `file`, `content` | `agent_id` | Append a text block to the file. Creates file if absent. |
| `delete` | `file` | `agent_id` | Delete a file. No-op (with warning) if not found. |
| `reload` | — | — | Explicitly flush `BootstrapLoader` cache and re-run `SkillsManager.discover()`. Always idempotent — safe to call even when nothing has changed. Called automatically after every mutating action. |

### `list` action output format

```
=== Global Bootstrap (bootstrap_dir) ===
  [exists] IDENTITY.md
  [missing] SOUL.md
  [exists] TOOLS.md
  [missing] MEMORY.md
  [missing] BOOTSTRAP.md
  [exists] USER.md

=== Global Skills (global_skills_dir) ===
  [exists] skills/python-debug/SKILL.md

=== HEARTBEAT.md ===
  [exists] HEARTBEAT.md

=== Agent: my-agent ===
  [exists] IDENTITY.md (override)
  [exists] skills/my-agent-skill/SKILL.md
```

When `agent_id` is not provided, the agent-specific section is omitted. Skills directories are scanned to enumerate existing skill names.

### Path resolution rules

1. Bootstrap `file` must be one of the known bootstrap filenames (`IDENTITY.md`, `SOUL.md`, `TOOLS.md`, `MEMORY.md`, `BOOTSTRAP.md`, `USER.md`), or `HEARTBEAT.md`, or a relative path starting with `skills/`.
2. Resolved paths:
   - Bootstrap files (no `agent_id`): `bootstrap_dir / filename`
   - Bootstrap files (with `agent_id`): `bootstrap_dir / "agents" / agent_id / filename`
   - Global skills: `global_skills_dir / skill_name / "SKILL.md"`
   - Per-agent skills: `bootstrap_dir / "agents" / agent_id / "skills" / skill_name / "SKILL.md"`
   - HEARTBEAT.md: `bootstrap_dir.parent / "HEARTBEAT.md"`
3. Any path containing `..` is rejected before resolution. After resolution, the path must satisfy one of:
   - Inside `bootstrap_dir`
   - Inside `global_skills_dir`
   - Equal to `bootstrap_dir.parent / "HEARTBEAT.md"` (the only permitted path outside both directories)
   Any other path is rejected.

### Registry wiring

`picoclaw/tools/registry.py` — in `_collect_builtin_tools()`, add to the module list:
```python
from picoclaw.tools.builtin import workspace as workspace_mod
# add workspace_mod to the existing for mod in [...] iteration
```

### HEARTBEAT.md special case

HEARTBEAT.md lives at `bootstrap_dir.parent / "HEARTBEAT.md"` and is owned by `HeartbeatService`.

- `read` → returns current instruction text via `HeartbeatService.get_status()["instruction"]`.
- `write` → calls `HeartbeatService.set_instruction(content)` (service writes atomically to disk).
- `append` → reads current content, appends, calls `HeartbeatService.set_instruction(merged)`.
- `patch_section` → reads current content, runs section-patch algorithm on it, calls `HeartbeatService.set_instruction(patched_full_content)`. The full patched file content is passed, not just the section body.
- `delete` → not permitted; HEARTBEAT.md must always exist.

Note: `HeartbeatService.set_instruction()` writes directly (non-atomic `write_text`). This is acceptable because HeartbeatService re-reads the file from disk on every tick; a partial write during a tick simply causes that tick to see old content, which is harmless. Upgrading to atomic writes inside `HeartbeatService` is out of scope for this feature.

---

## Section Patching Algorithm

```
input: file content (str), heading (str), new_body (str)

1. Split file into lines.
2. Find the first line matching "## {heading}" (case-insensitive strip).
3. Collect lines from that line until the next "## " heading or end-of-file.
4. Replace that span with ["## {heading}", "", new_body].
5. If heading not found: append "\n\n## {heading}\n\n{new_body}" to file.
6. Return joined lines.
```

---

## Atomic Write Pattern

All `write`, `patch_section`, `append`, and `delete` operations follow:

```python
tmp = target_path.with_suffix(target_path.suffix + ".tmp")
tmp.write_text(new_content, encoding="utf-8")
tmp.replace(target_path)          # atomic on POSIX
bootstrap_loader.reload()
skills_manager.discover()
```

- `delete` on a skill: deletes `SKILL.md`. The parent `<skill-name>/` directory is also removed if it becomes empty after deletion. No-op with warning if file not found.
- `skills_manager.discover()` is always called after every mutating action, even bootstrap-only writes. This is a minor perf cost but ensures cache coherence without conditional logic.

---

## Hot-Reload Flow

```
agent calls workspace(write/patch/append/delete)
  └─ WorkspaceController writes to disk (atomic)
  └─ bootstrap_loader.reload()        ← clears in-memory cache
  └─ skills_manager.discover()        ← re-scans skill dirs
  └─ returns success string

next turn:
  PromptBuilder.build() calls bootstrap_loader.get(...)
    └─ cache miss → re-reads from disk → new content injected
```

Because `PromptBuilder.build()` is called fresh every turn, updated content appears in the system prompt immediately on the next message.

---

## LLM-Facing Tool Description (summary)

The `workspace` tool description explains:
- What files exist and what each one does.
- How to choose `global` vs `agent_id` scope.
- That changes take effect on the next turn automatically.
- Examples: "update my personality", "remember user prefers concise answers", "add a skill for Python debugging".

---

## Error Handling

| Condition | Response |
|-----------|----------|
| Unknown `action` | `"error: unknown action '{action}'"` |
| `file` not in allowed set | `"error: '{file}' is not a managed workspace file"` |
| Path traversal attempt | `"error: path '{file}' escapes the workspace boundary"` |
| `read` on non-existent file | `"(file does not exist yet)"` — not an error |
| `patch_section` heading not found | Section appended; success returned with note |
| Disk write failure | `"error: failed to write '{path}': {os_error}"` |

---

## Testing

- `TestWorkspaceController` — unit tests for each action using a `tmp_path` fixture.
- `TestWorkspaceSectionPatch` — edge cases: heading not found, heading at EOF, multiple headings with same prefix.
- `TestWorkspacePathSafety` — path traversal attempts rejected.
- `TestWorkspaceHotReload` — verify `bootstrap_loader.reload()` and `skills_manager.discover()` are called after mutating actions.
- `TestWorkspaceToolRegistration` — verify `workspace` appears in `get_all_tools()`.

---

## Files Changed

| File | Change |
|------|--------|
| `picoclaw/tools/builtin/workspace.py` | **New** — `WorkspaceController`, `init_workspace`, `workspace` tool |
| `picoclaw/tools/builtin/__init__.py` | Add `workspace` module |
| `picoclaw/tools/registry.py` | Add `workspace_mod` to builtin scan |
| `picoclaw/cli/main.py` | Call `init_workspace()` at startup |
| `tests/test_workspace_tool.py` | **New** — full test suite |
