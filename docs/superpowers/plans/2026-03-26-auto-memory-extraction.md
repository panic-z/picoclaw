# Auto Memory Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After every real user turn, automatically extract memorable facts from the conversation via a background LLM call and save them to MemoryStore, so PicoClaw learns user preferences without manual `/remember` commands.

**Architecture:** A new `MemoryExtractor` class runs on a dedicated `LANE_MEMORY` background lane, fires after `Router.route()` saves the turn, calls the LLM for a JSON array of facts, deduplicates each candidate against existing memories using TF-IDF cosine similarity, and saves non-duplicates to `MemoryStore`. The hook is skipped for commands and announce messages.

**Tech Stack:** Python 3.11+, existing `TFIDFSearch` (picoclaw/memory/search.py), existing `MemoryStore` (picoclaw/memory/store.py), existing `CommandQueue` / `LaneQueue` concurrency system.

---

## File Map

| Action | Path | Responsibility |
|--------|------|---------------|
| Create | `picoclaw/memory/extractor.py` | `MemoryExtractor` class — LLM call, JSON parse, dedup, save |
| Modify | `picoclaw/concurrency/queue.py` | Add `LANE_MEMORY = "memory"` constant |
| Modify | `picoclaw/core/config.py` | Add `memory_auto_extract`, `memory_extract_model`, `memory_dedup_threshold` |
| Modify | `picoclaw/routing/router.py` | Add `set_memory_extractor()` method; fire extraction job in `route()` |
| Modify | `picoclaw/cli/main.py` | Wire `MemoryExtractor`; set `LANE_MEMORY` concurrency; resize thread pool |
| Create | `tests/test_auto_memory.py` | Unit + integration tests |

---

## Task 1: Add `LANE_MEMORY` constant

**Files:**
- Modify: `picoclaw/concurrency/queue.py:8-12`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_auto_memory.py
from picoclaw.concurrency.queue import LANE_MEMORY

def test_lane_memory_constant():
    assert LANE_MEMORY == "memory"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_auto_memory.py::test_lane_memory_constant -v`
Expected: FAIL with `ImportError: cannot import name 'LANE_MEMORY'`

- [ ] **Step 3: Add the constant**

In `picoclaw/concurrency/queue.py`, after line 12 (`LANE_ANNOUNCE = "announce"`), add:

```python
LANE_MEMORY = "memory"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_auto_memory.py::test_lane_memory_constant -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/concurrency/queue.py tests/test_auto_memory.py
git commit -m "feat: add LANE_MEMORY concurrency lane constant"
```

---

## Task 2: Add config fields

**Files:**
- Modify: `picoclaw/core/config.py:54-57`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_auto_memory.py`:

```python
from picoclaw.core.config import Config

def test_config_defaults():
    config = Config()
    assert config.memory_auto_extract is True
    assert config.memory_extract_model is None
    assert config.memory_dedup_threshold == 0.85

def test_config_env_override(monkeypatch):
    monkeypatch.setenv("PICOCLAW_MEMORY_AUTO_EXTRACT", "false")
    monkeypatch.setenv("PICOCLAW_MEMORY_EXTRACT_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("PICOCLAW_MEMORY_DEDUP_THRESHOLD", "0.7")
    config = Config.load()
    assert config.memory_auto_extract is False
    assert config.memory_extract_model == "gpt-4o-mini"
    assert config.memory_dedup_threshold == 0.7
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_auto_memory.py::test_config_defaults tests/test_auto_memory.py::test_config_env_override -v`
Expected: FAIL with `AttributeError: 'Config' object has no attribute 'memory_auto_extract'`

- [ ] **Step 3: Add config fields**

In `picoclaw/core/config.py`, after line 57 (`spawn_max_depth: int = 2`), add:

```python
    # Auto memory extraction
    memory_auto_extract: bool = True
    memory_extract_model: str | None = None
    memory_dedup_threshold: float = 0.85
```

In `picoclaw/core/config.py`, inside `_load_from_env`, after the last `PICOCLAW_SPAWN_MAX_DEPTH` block (line 162), add:

```python
        if val := os.getenv("PICOCLAW_MEMORY_AUTO_EXTRACT"):
            self.memory_auto_extract = val.lower() not in ("false", "0", "no")
        if val := os.getenv("PICOCLAW_MEMORY_EXTRACT_MODEL"):
            self.memory_extract_model = val
        if val := os.getenv("PICOCLAW_MEMORY_DEDUP_THRESHOLD"):
            try:
                self.memory_dedup_threshold = float(val)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_MEMORY_DEDUP_THRESHOLD '{val}', using default: {self.memory_dedup_threshold}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_auto_memory.py::test_config_defaults tests/test_auto_memory.py::test_config_env_override -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/core/config.py tests/test_auto_memory.py
git commit -m "feat: add memory_auto_extract config fields"
```

---

## Task 3: Implement `MemoryExtractor`

**Files:**
- Create: `picoclaw/memory/extractor.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_auto_memory.py`:

```python
from unittest.mock import MagicMock, patch
from picoclaw.memory.extractor import MemoryExtractor

def _make_extractor(response_text='["user likes Python", "user is based in Tokyo"]',
                    existing_memories=None, threshold=0.85):
    provider = MagicMock()
    provider.chat.return_value = MagicMock(content=response_text)
    memory_store = MagicMock()
    memory_store.list_recent.return_value = existing_memories or []
    return MemoryExtractor(
        provider=provider,
        memory_store=memory_store,
        dedup_threshold=threshold,
    ), provider, memory_store


def test_extractor_saves_facts():
    extractor, provider, memory_store = _make_extractor()
    saved = extractor.extract_and_save("I live in Tokyo", "Got it!", agent_id="default")
    assert len(saved) == 2
    assert memory_store.add.call_count == 2
    calls = [c.args[0] for c in memory_store.add.call_args_list]
    assert "user likes Python" in calls
    assert "user is based in Tokyo" in calls


def test_extractor_deduplicates():
    from picoclaw.memory.store import MemoryResult
    from datetime import datetime
    existing = [
        MemoryResult(
            id="mem_001", text="user is based in Tokyo", score=1.0,
            source="user", timestamp=datetime.now(), agent_id="default",
        )
    ]
    extractor, provider, memory_store = _make_extractor(
        response_text='["user is in Tokyo", "user likes Python"]',
        existing_memories=existing,
        threshold=0.6,
    )
    saved = extractor.extract_and_save("I live in Tokyo", "Got it!", agent_id="default")
    # "user is in Tokyo" should be deduped against "user is based in Tokyo"
    assert len(saved) == 1
    assert saved[0] == "user likes Python"


def test_extractor_handles_bad_json():
    extractor, provider, memory_store = _make_extractor(response_text="not json")
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []
    memory_store.add.assert_not_called()


def test_extractor_handles_exception():
    provider = MagicMock()
    provider.chat.side_effect = RuntimeError("LLM down")
    memory_store = MagicMock()
    memory_store.list_recent.return_value = []
    extractor = MemoryExtractor(provider=provider, memory_store=memory_store)
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []


def test_extractor_empty_response():
    extractor, provider, memory_store = _make_extractor(response_text="[]")
    saved = extractor.extract_and_save("hello", "hi", agent_id="default")
    assert saved == []
    memory_store.add.assert_not_called()


def test_extractor_uses_model_override():
    provider = MagicMock()
    provider.chat.return_value = MagicMock(content='["fact"]')
    memory_store = MagicMock()
    memory_store.list_recent.return_value = []
    extractor = MemoryExtractor(provider=provider, memory_store=memory_store, model="gpt-4o-mini")
    extractor.extract_and_save("hi", "hello", agent_id="default")
    call_kwargs = provider.chat.call_args[1]
    assert call_kwargs.get("model") == "gpt-4o-mini"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_auto_memory.py -k "extractor" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picoclaw.memory.extractor'`

- [ ] **Step 3: Implement `MemoryExtractor`**

Create `picoclaw/memory/extractor.py`:

```python
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.core.providers.base import BaseProvider
    from picoclaw.memory.store import MemoryStore

from picoclaw.memory.search import TFIDFSearch

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """\
You are a memory extraction assistant. Extract facts about the user \
from the conversation exchange below that are worth remembering long-term.

Categories to capture:
- Personal details (name, location, job, timezone, language, demographics)
- Preferences (likes/dislikes, communication style, tool or tech choices)
- Ongoing projects or goals the user mentions
- Corrections the user made to previously wrong information

Rules:
- Return ONLY a JSON array of short, atomic, self-contained strings.
- Each fact must make sense without any surrounding context.
- Return [] if nothing is worth remembering.
- Do NOT include transient remarks, pleasantries, or small talk.\
"""


class MemoryExtractor:
    """Extract memorable facts from a conversation turn and save to MemoryStore.

    Runs the extraction LLM call synchronously; callers are responsible for
    dispatching to a background lane so the user response path is not blocked.
    """

    def __init__(
        self,
        provider: "BaseProvider",
        memory_store: "MemoryStore",
        model: str | None = None,
        dedup_threshold: float = 0.85,
    ) -> None:
        self._provider = provider
        self._memory_store = memory_store
        self._model = model
        self._dedup_threshold = dedup_threshold
        self._search = TFIDFSearch()

    def extract_and_save(
        self,
        user_message: str,
        agent_response: str,
        agent_id: str,
    ) -> list[str]:
        """Extract facts from a turn and persist non-duplicate ones.

        Returns the list of fact strings that were actually saved.
        Returns [] on any error (errors are logged, never raised).
        """
        try:
            return self._extract_and_save(user_message, agent_response, agent_id)
        except Exception as exc:
            logger.warning("Auto memory extraction failed: %s", exc)
            return []

    def _extract_and_save(
        self,
        user_message: str,
        agent_response: str,
        agent_id: str,
    ) -> list[str]:
        user_turn = f"User: {user_message}\nAssistant: {agent_response}"
        kwargs: dict = dict(
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_turn},
            ]
        )
        if self._model:
            kwargs["model"] = self._model

        response = self._provider.chat(**kwargs)
        raw = (response.content or "").strip()

        try:
            candidates: list[str] = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            if raw:
                logger.debug("Memory extractor got non-JSON response: %s", raw[:120])
            return []

        if not isinstance(candidates, list):
            return []

        candidates = [c for c in candidates if isinstance(c, str) and c.strip()]
        if not candidates:
            return []

        existing = self._memory_store.list_recent(agent_id=agent_id, limit=500)
        existing_texts = [m.text for m in existing]

        saved: list[str] = []
        for candidate in candidates:
            if self._is_duplicate(candidate, existing_texts):
                logger.debug("Skipping duplicate fact: %s", candidate[:80])
                continue
            self._memory_store.add(candidate.strip(), source="auto", agent_id=agent_id)
            existing_texts.append(candidate)  # include in future dedup checks this turn
            saved.append(candidate)

        if saved:
            logger.debug("Auto-saved %d fact(s) for agent=%s", len(saved), agent_id)
        return saved

    def _is_duplicate(self, candidate: str, existing_texts: list[str]) -> bool:
        """Return True if candidate is semantically similar to any existing memory."""
        if not existing_texts:
            return False

        corpus_raw = existing_texts + [candidate]
        tokenized_corpus = [self._search.tokenize(t) for t in corpus_raw]
        candidate_tokens = tokenized_corpus[-1]
        if not candidate_tokens:
            return False

        candidate_vec = self._search.compute_tfidf(candidate_tokens, tokenized_corpus)

        for tokens in tokenized_corpus[:-1]:
            if not tokens:
                continue
            existing_vec = self._search.compute_tfidf(tokens, tokenized_corpus)
            if self._search.cosine_similarity(candidate_vec, existing_vec) >= self._dedup_threshold:
                return True
        return False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_auto_memory.py -k "extractor" -v`
Expected: all 7 extractor tests PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/memory/extractor.py tests/test_auto_memory.py
git commit -m "feat: implement MemoryExtractor with LLM extraction and TF-IDF dedup"
```

---

## Task 4: Wire `MemoryExtractor` into `Router`

**Files:**
- Modify: `picoclaw/routing/router.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_auto_memory.py`:

```python
from unittest.mock import MagicMock, ANY
from picoclaw.routing.router import Router
from picoclaw.channels.base import InboundMessage


def _make_router(memory_extractor=None):
    binding_table = MagicMock()
    binding_table.resolve.return_value = ("default", None)
    agent_manager = MagicMock()
    agent_config = MagicMock()
    agent_config.dm_scope = "per-peer"
    agent_manager.get_config.return_value = agent_config
    mock_loop = MagicMock()
    mock_loop.run.return_value = "response text"
    mock_loop.messages = []
    mock_loop.tools = {}
    agent_manager.create_agent_loop.return_value = mock_loop
    store = MagicMock()
    store.get_or_create_session.return_value = "sess1"
    store.load_session.return_value = []
    command_handler = MagicMock()
    command_handler.parse.return_value = MagicMock(handled=False)
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs, agent_id="default": command_handler,
    )
    if memory_extractor:
        router.set_memory_extractor(memory_extractor)
    return router, mock_loop


def _make_inbound(text="hello", is_command=False):
    return InboundMessage(
        channel="cli",
        account_id="user1",
        peer_id="peer1",
        text=("/help" if is_command else text),
        raw={},
    )


def test_router_fires_extraction_after_turn():
    extractor = MagicMock()
    router, _ = _make_router(memory_extractor=extractor)
    router.route(_make_inbound("I love Python"))
    extractor.extract_and_save.assert_called_once_with(
        user_message="I love Python",
        agent_response="response text",
        agent_id="default",
    )


def test_router_skips_extraction_for_commands():
    extractor = MagicMock()
    router, _ = _make_router(memory_extractor=extractor)
    router.route(_make_inbound(is_command=True))
    extractor.extract_and_save.assert_not_called()


def test_router_skips_extraction_when_no_extractor():
    router, _ = _make_router()  # no extractor
    # Should not raise
    router.route(_make_inbound("hello"))


def test_router_skips_extraction_for_announce():
    extractor = MagicMock()
    router, _ = _make_router(memory_extractor=extractor)
    inbound = InboundMessage(
        channel="internal",
        account_id="user1",
        peer_id="peer1",
        text="child result",
        raw={},
        target_session_key="agent:default:direct:user1",
    )
    # _route_announce path — patch it to avoid full setup
    router._route_announce = MagicMock(return_value="ok")
    router.route(inbound)
    extractor.extract_and_save.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_auto_memory.py -k "router" -v`
Expected: FAIL with `AttributeError: 'Router' object has no attribute 'set_memory_extractor'`

- [ ] **Step 3: Add extractor support to Router**

In `picoclaw/routing/router.py`, add to `__init__` (after `self._session_locks_mutex` on line 35):

```python
        self._memory_extractor = None
```

Add a new method after `_get_session_lock` (after line 104):

```python
    def set_memory_extractor(self, extractor) -> None:
        """Register a MemoryExtractor to run after each real user turn."""
        self._memory_extractor = extractor
```

In `route()`, replace lines 96–97:

```python
            self._store.save_turn(agent.messages)

            # Fire background memory extraction for real user messages.
            # Captured in locals to avoid closure-over-variable bugs.
            if self._memory_extractor and not inbound.text.startswith("/"):
                _user_text = inbound.text
                _response = response
                _agent_id = agent_id
                self._command_queue.enqueue(
                    "memory",
                    lambda: self._memory_extractor.extract_and_save(
                        user_message=_user_text,
                        agent_response=_response,
                        agent_id=_agent_id,
                    ),
                )

            return response
```

Also add `self._command_queue = command_queue` — but wait, `Router` does not currently hold a reference to `command_queue`. We need to add it to `__init__`. Modify `Router.__init__` signature and body:

```python
    def __init__(
        self,
        binding_table: BindingTable,
        agent_manager: "AgentManager",
        store: "SessionStore",
        tools: list["Tool"],
        command_handler_factory: Callable,
        command_queue=None,      # <-- add this
    ):
        self._binding_table = binding_table
        self._agent_manager = agent_manager
        self._store = store
        self._tools = tools
        self._command_handler_factory = command_handler_factory
        self._command_queue = command_queue   # <-- add this
        self._memory_extractor = None
        self._session_locks: dict[str, threading.Lock] = {}
        self._session_locks_mutex = threading.Lock()
```

And in `cli/main.py`, pass `command_queue` when constructing `Router` (Task 5 handles this).

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_auto_memory.py -k "router" -v`
Expected: all 4 router tests PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/routing/router.py tests/test_auto_memory.py
git commit -m "feat: add MemoryExtractor hook to Router.route()"
```

---

## Task 5: Wire everything in `cli/main.py`

**Files:**
- Modify: `picoclaw/cli/main.py:222-243`

- [ ] **Step 1: No new test needed** — covered by existing integration; verify existing tests still pass:

Run: `pytest tests/ -x -q`
Expected: all existing tests PASS

- [ ] **Step 2: Update `cli/main.py`**

**(a)** Add imports at the top of `main.py`, after line 29 (`from picoclaw.concurrency.queue import LANE_SUBAGENT, LANE_ANNOUNCE`):

```python
from picoclaw.concurrency.queue import LANE_SUBAGENT, LANE_ANNOUNCE, LANE_MEMORY
from picoclaw.memory.extractor import MemoryExtractor
```

**(b)** Pass `command_queue` to `Router` constructor. Replace lines 222–228:

```python
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=tools,
        command_handler_factory=None,  # Set below after all dependencies
        command_queue=command_queue,
    )
```

**(c)** After line 237 (`command_queue.set_concurrency(LANE_ANNOUNCE, config.spawn_max_global)`), add:

```python
    command_queue.set_concurrency(LANE_MEMORY, 1)
```

**(d)** Update the `total_workers` calculation on line 242 to include `LANE_MEMORY`:

```python
    total_workers = 1 + 1 + 1 + 1 + config.spawn_max_global + config.spawn_max_global + 8
    LaneQueue.resize_shared_executor(max(32, total_workers))
```

**(e)** After line 243 (the `resize_shared_executor` call), add the extractor wiring:

```python
    # Wire auto memory extractor
    if config.memory_auto_extract:
        memory_extractor = MemoryExtractor(
            provider=agent_manager.get_provider(),
            memory_store=memory_store,
            model=config.memory_extract_model,
            dedup_threshold=config.memory_dedup_threshold,
        )
        router.set_memory_extractor(memory_extractor)
```

Note: `agent_manager.get_provider()` — check whether this method exists in the next step. If not, pass `provider` directly (it is already constructed earlier in `main()`). Look at how `AgentManager` exposes the provider; if there is no `get_provider()`, replace with the local `provider` variable that was used to construct the agent manager.

- [ ] **Step 3: Verify `AgentManager` provider access**

Run: `grep -n "provider" picoclaw/agents/manager.py | head -20`

If `AgentManager` stores the provider directly (e.g., as `self._provider` or accepts it in `__init__`), add a `get_provider()` accessor. If the provider is constructed outside `AgentManager` (just passed into `Config`), use the local variable directly. Adjust step 2(e) accordingly so no `AttributeError` occurs.

- [ ] **Step 4: Run the full test suite**

Run: `pytest tests/ -x -q`
Expected: all tests PASS

- [ ] **Step 5: Smoke-test manually**

Start the CLI: `python -m picoclaw`
Send: `My name is Alex and I prefer concise answers.`
Check memories: `/memories`
Expected: at least one auto-extracted fact visible (e.g. `"user's name is Alex"`, `"user prefers concise answers"`).

- [ ] **Step 6: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat: wire MemoryExtractor into CLI startup and Router"
```

---

## Task 6: Full test run and cleanup

- [ ] **Step 1: Run entire test suite**

Run: `pytest tests/ -v`
Expected: all tests PASS, no warnings about unclosed resources

- [ ] **Step 2: Check for linter errors**

Run: `ruff check picoclaw/memory/extractor.py picoclaw/routing/router.py picoclaw/core/config.py picoclaw/concurrency/queue.py picoclaw/cli/main.py`
Expected: no errors

- [ ] **Step 3: Commit final cleanup if any**

```bash
git add -A
git commit -m "chore: fix any lint issues in auto memory extraction"
```

---

## Self-Review

**Spec coverage:**
- ✓ Extraction trigger: `LANE_MEMORY` background lane fired after `save_turn()` in `route()`
- ✓ Scope: commands skipped via `startswith("/")` check; announce skipped (hook not in `_route_announce`)
- ✓ Extraction model override: `model` param passed to `provider.chat(model=...)`
- ✓ Deduplication: `_is_duplicate()` using `TFIDFSearch.compute_tfidf` + `cosine_similarity`
- ✓ Error isolation: outer `try/except` in `extract_and_save`, logs WARNING, returns `[]`
- ✓ Config flag `memory_auto_extract` default `True`: Task 2
- ✓ All 7 test cases from spec: Tasks 3 and 4

**Placeholder scan:** None found. All steps contain actual code.

**Type consistency:**
- `MemoryExtractor.extract_and_save(user_message, agent_response, agent_id)` — matches usage in router lambda
- `Router.set_memory_extractor(extractor)` — matches call in `cli/main.py`
- `LANE_MEMORY` imported from `picoclaw.concurrency.queue` everywhere it is used

**One implementation note from self-review:** `MemoryStore.list_recent(limit=500)` is used for dedup — if a user has >500 memories the oldest will not be checked. This is an acceptable tradeoff; the dedup window can be increased via a constant if needed in the future.
