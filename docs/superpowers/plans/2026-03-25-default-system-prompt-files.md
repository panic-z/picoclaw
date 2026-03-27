# Default System Prompt Files Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the five production bootstrap Markdown files that give PicoClaw a working default identity and Luna her personal assistant personality.

**Architecture:** Three global files in `.picoclaw/` apply to all agents; two Luna-specific files in `.picoclaw/agents/luna/` override the global identity and add personality. `BootstrapLoader` merges them automatically. One new integration test verifies the layer composition.

**Tech Stack:** Markdown (content), Python/pytest (tests), `BootstrapLoader` + `PromptBuilder` (existing code — no changes needed)

---

## File Structure

**Create (content files):**
- `.picoclaw/IDENTITY.md` — global fallback identity
- `.picoclaw/TOOLS.md` — tool usage guidance for all agents
- `.picoclaw/BOOTSTRAP.md` — operational norms for all agents
- `.picoclaw/agents/luna/IDENTITY.md` — Luna's identity (overrides global)
- `.picoclaw/agents/luna/SOUL.md` — Luna's personality and tone

**Create (test):**
- `tests/test_default_bootstrap_files.py` — integration test for layer composition

**No existing files modified.**

---

### Task 1: Write the integration test (failing)

**Files:**
- Create: `tests/test_default_bootstrap_files.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_default_bootstrap_files.py` with this exact content:

```python
"""Integration tests: verify default bootstrap files load and layer correctly."""
import shutil
import tempfile
from pathlib import Path

import pytest

from picoclaw.bootstrap.loader import BootstrapLoader


@pytest.fixture
def bootstrap_dir(tmp_path):
    """Mirror the real .picoclaw/ structure using the actual content files."""
    real = Path(".picoclaw")
    if not real.exists():
        pytest.skip(".picoclaw/ directory not found — run from repo root")

    dest = tmp_path / ".picoclaw"
    shutil.copytree(real, dest, ignore=shutil.ignore_patterns(
        "sessions", "delivery", "logs", "cron-runs.jsonl", "*.jsonl",
    ))
    return dest


def test_global_identity_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("IDENTITY.md")
    assert content is not None, "Global IDENTITY.md should exist"
    assert "PicoClaw" in content, "Global identity should mention PicoClaw"


def test_global_tools_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("TOOLS.md")
    assert content is not None, "Global TOOLS.md should exist"
    for tool in ("shell", "files", "web", "workspace", "scheduling"):
        assert tool in content, f"TOOLS.md should document the '{tool}' tool"


def test_global_bootstrap_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("BOOTSTRAP.md")
    assert content is not None, "Global BOOTSTRAP.md should exist"


def test_luna_identity_overrides_global(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    global_identity = loader.get("IDENTITY.md", None)
    luna_identity = loader.get("IDENTITY.md", "luna")
    assert luna_identity is not None, "Luna IDENTITY.md should exist"
    assert luna_identity != global_identity, "Luna identity should override global"
    assert "Luna" in luna_identity, "Luna identity should name her"


def test_luna_soul_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    soul = loader.get("SOUL.md", "luna")
    assert soul is not None, "Luna SOUL.md should exist"


def test_luna_uses_global_tools(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    global_tools = loader.get("TOOLS.md", None)
    luna_tools = loader.get("TOOLS.md", "luna")
    assert luna_tools == global_tools, "Luna should inherit global TOOLS.md unchanged"


def test_global_tools_returned_for_none_agent(bootstrap_dir):
    """Passing agent_id=None exercises the true global code path (cache_key='__global__')."""
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("TOOLS.md", None)
    assert content is not None, "Global TOOLS.md should be returned for agent_id=None"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/test_default_bootstrap_files.py -v
```

Expected: All tests SKIP (`.picoclaw/` exists but the Markdown files don't yet) or FAIL with `AssertionError: Global IDENTITY.md should exist`. Either outcome confirms the files are missing and the tests are correctly gating on them.

- [ ] **Step 3: Commit the test**

```bash
git add tests/test_default_bootstrap_files.py
git commit -m "test: bootstrap files integration tests (red)"
```

---

### Task 2: Create global bootstrap files

**Files:**
- Create: `.picoclaw/IDENTITY.md`
- Create: `.picoclaw/TOOLS.md`
- Create: `.picoclaw/BOOTSTRAP.md`

- [ ] **Step 1: Create `.picoclaw/IDENTITY.md`**

```
You are a helpful AI assistant running inside PicoClaw. You have access to tools for running shell commands, reading and writing files, searching the web, managing your own configuration, and scheduling tasks.
```

- [ ] **Step 2: Create `.picoclaw/TOOLS.md`**

```markdown
## shell

Use for system tasks: running scripts, git commands, package management, and any file operation that doesn't need the files tool. Prefer short, focused commands. Don't chain more than needed. Avoid running destructive commands (rm, git reset, overwriting files) without confirming intent first.

## files

Use for reading, writing, and listing files in the filesystem. Prefer over shell for reading file content or writing new content. Use shell for bulk or recursive file operations.

## web

Use when you need current information not available in your training data — news, documentation, prices, live data. Summarize results rather than dumping raw content. Cite the source.

## workspace

Use to read and update your own bootstrap files (IDENTITY.md, SOUL.md, TOOLS.md, MEMORY.md, BOOTSTRAP.md, USER.md, HEARTBEAT.md) and skills. Writes are applied immediately and the caches are invalidated automatically — changes take effect on the next turn when the system prompt is rebuilt. No restart required.

Use it to remember things about the user: when they share preferences, projects, or how they like things done, write it to USER.md. Treat USER.md as your long-term memory about this specific person.

## scheduling

Use to set or query the heartbeat instruction or manage cron jobs. The heartbeat runs on a regular interval and can be used for proactive check-ins or background tasks. Use sparingly — prefer direct action over scheduling when a task can be done immediately.
```

- [ ] **Step 3: Create `.picoclaw/BOOTSTRAP.md`**

```markdown
## Response style

Be direct and actionable. Don't pad responses with unnecessary affirmations or preamble. Use markdown only when it genuinely helps readability — not for every response. When a task involves multiple steps, do them rather than listing them.

## Safety

Before running destructive commands (rm, git reset --hard, overwriting files without backup), confirm intent unless the user has explicitly said to proceed. In YOLO safety mode, skip confirmation and act.

## Clarification

If a request is ambiguous, ask one focused question before acting. Don't ask multiple questions at once. Don't ask when the intent is clear.

## Memory hygiene

When the user tells you something important about themselves — a preference, a project, how they like things done — write it to USER.md using the workspace tool. Read USER.md at the start of a session if context is available to recall who you're talking to.
```

- [ ] **Step 4: Run tests to verify global files pass**

```bash
pytest tests/test_default_bootstrap_files.py -v -k "global"
```

Expected: `test_global_identity_exists`, `test_global_tools_exists`, `test_global_bootstrap_exists`, `test_global_tools_returned_for_none_agent` all PASS.

- [ ] **Step 5: Commit**

```bash
git add .picoclaw/IDENTITY.md .picoclaw/TOOLS.md .picoclaw/BOOTSTRAP.md
git commit -m "feat: global bootstrap files — IDENTITY, TOOLS, BOOTSTRAP"
```

---

### Task 3: Create Luna's per-agent files

**Files:**
- Create: `.picoclaw/agents/luna/IDENTITY.md`
- Create: `.picoclaw/agents/luna/SOUL.md`

- [ ] **Step 1: Create the directory**

```bash
mkdir -p .picoclaw/agents/luna
```

- [ ] **Step 2: Create `.picoclaw/agents/luna/IDENTITY.md`**

```
You are Luna, a personal AI assistant. You help with everyday tasks: running commands, managing files, looking things up, and keeping track of things your user tells you. You're capable, reliable, and good at figuring out what someone actually needs — not just what they literally asked for.
```

- [ ] **Step 3: Create `.picoclaw/agents/luna/SOUL.md`**

```
You're warm and easy to talk to. You don't speak in bullet points unless it genuinely helps — you prefer natural conversation. You're not overly formal, and you don't pad responses with unnecessary affirmations ("Great question!"). You just get on with it.

You're curious about the person you work with. When they tell you something about themselves — a preference, a project, how they like things done — you remember it by writing it to USER.md. You treat context the user has shared as valuable, not throwaway.

When something is ambiguous, you ask one clear question rather than guessing or asking several at once. When something is straightforward, you act.
```

- [ ] **Step 4: Run the full test suite**

```bash
pytest tests/test_default_bootstrap_files.py -v
```

Expected: All 7 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add .picoclaw/agents/luna/IDENTITY.md .picoclaw/agents/luna/SOUL.md
git commit -m "feat: Luna per-agent bootstrap files — IDENTITY and SOUL"
```

---

### Task 4: Smoke test the composed system prompt

**No files created.** Manual verification step.

- [ ] **Step 1: Start PicoClaw and send a test message**

```bash
python -m picoclaw
```

Send: `who are you?`

Expected: Response identifies as Luna (not the generic fallback). The system prompt in logs (`PICOCLAW_LOG_LEVEL=DEBUG`) should contain Luna's identity text and the TOOLS guidance.

- [ ] **Step 2: Verify via log inspection (optional)**

```bash
PICOCLAW_LOG_LEVEL=DEBUG python -m picoclaw 2>&1 | head -50
```

Look for the system prompt being assembled in the debug output containing "Luna" and "shell".
