# Automatic Memory Extraction

## Overview

After every real user turn, PicoClaw automatically extracts memorable facts from the conversation and saves them to `MemoryStore`. Extraction runs asynchronously on a dedicated `LANE_MEMORY` lane so it never adds latency to the user response. Facts are deduplicated using TF-IDF cosine similarity before saving.

This builds on the existing `MemoryStore`, `MemorySearch`, and `PromptBuilder` infrastructure. Manually saved memories (via `/remember`) continue to work exactly as before.

## Requirements

| Requirement | Decision |
|-------------|----------|
| Extraction trigger | After `Router.route()` saves the turn, fire-and-forget on `LANE_MEMORY` |
| Scope | Real user turns only; commands (`/…`) and announce messages skipped |
| Extraction model | Same provider as main agent; configurable override for cheaper model |
| Deduplication | TF-IDF cosine similarity ≥ threshold → skip; otherwise save |
| Error isolation | Any exception is logged at WARNING level and silently dropped |
| Enable/disable | Config flag `memory_auto_extract` (default `True`) |

## Architecture

### Data Flow

```
User message
     │
     ▼
Router.route()
     │
     ├─► AgentLoop.run() ──► LLM ──► response        (existing)
     │
     ├─► SessionStore.save_turn()                      (existing)
     │
     └─► CommandQueue.enqueue(LANE_MEMORY, job)        ← NEW
                  │
                  ▼  (background, non-blocking)
           MemoryExtractor.extract_and_save(
               user_message, agent_response, agent_id
           )
                  │
                  ├─► LLM extraction call → ["fact1", "fact2", …]
                  │
                  ├─► TF-IDF dedup check per candidate fact
                  │
                  └─► MemoryStore.add() for each non-duplicate
```

### New Components

| Component | File | Purpose |
|-----------|------|---------|
| `MemoryExtractor` | `picoclaw/memory/extractor.py` | LLM extraction + dedup |
| `LANE_MEMORY` | `picoclaw/concurrency/queue.py` | Dedicated background lane (concurrency 1) |

### Modified Components

| Component | Change |
|-----------|--------|
| `PicoClawConfig` | Three new config fields |
| `Router` | Fire extraction job after `save_turn()` |
| `cli/main.py` | Wire `MemoryExtractor`; set `LANE_MEMORY` concurrency; resize thread pool |

## Component Design

### `MemoryExtractor`

```python
class MemoryExtractor:
    def __init__(
        self,
        provider: BaseProvider,
        memory_store: MemoryStore,
        model: str | None = None,       # None → use provider default
        dedup_threshold: float = 0.85,
    ) -> None: ...

    def extract_and_save(
        self,
        user_message: str,
        agent_response: str,
        agent_id: str,
    ) -> list[str]:                     # returns saved facts (empty list on error)
        ...
```

**Algorithm:**

1. Build the extraction prompt (see below) and call `provider.chat()` with `model` override if set.
2. Parse the response as a JSON array of strings. If parsing fails, return `[]`.
3. Load all existing memories for `agent_id` from `MemoryStore`.
4. For each candidate fact:
   - Compute TF-IDF cosine similarity against each existing memory text.
   - If max similarity ≥ `dedup_threshold` → skip (near-duplicate).
   - Otherwise → `memory_store.add(text=fact, agent_id=agent_id)`.
5. Log the number of facts saved at `DEBUG` level.
6. Any exception at any step is caught, logged at `WARNING`, and the method returns `[]`.

### Extraction Prompt

**System:**
```
You are a memory extraction assistant. Extract facts about the user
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
- Do NOT include transient remarks, pleasantries, or small talk.
```

**User:**
```
User: {user_message}
Assistant: {agent_response}
```

### Deduplication

Uses the existing `MemorySearch.compute_tfidf` and `MemorySearch.cosine_similarity` utilities:

```python
all_texts = [m["text"] for m in existing_memories]
if all_texts:
    corpus = all_texts + [candidate]
    tfidf = compute_tfidf(corpus)
    candidate_vec = tfidf[-1]
    for existing_vec in tfidf[:-1]:
        if cosine_similarity(existing_vec, candidate_vec) >= self._dedup_threshold:
            break   # skip
    else:
        memory_store.add(candidate, agent_id=agent_id)
else:
    memory_store.add(candidate, agent_id=agent_id)
```

## Configuration

Three new fields in `PicoClawConfig`:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `memory_auto_extract` | `bool` | `True` | Enable/disable automatic extraction entirely |
| `memory_extract_model` | `str \| None` | `None` | Override model for extraction call (e.g. `gpt-4o-mini`) |
| `memory_dedup_threshold` | `float` | `0.85` | Cosine similarity threshold for deduplication |

## Integration

### `Router.route()` hook

After `self._store.save_turn(agent.messages)`:

```python
if self._memory_extractor and not inbound.text.startswith("/"):
    _user_text = inbound.text
    _response  = response
    _agent_id  = agent_id
    self._command_queue.enqueue(
        LANE_MEMORY,
        lambda: self._memory_extractor.extract_and_save(
            user_message=_user_text,
            agent_response=_response,
            agent_id=_agent_id,
        )
    )
```

Captured in local variables to avoid closure-over-loop bugs.

The hook is **not** added to `_route_announce()` — internal child-agent turns are not user conversations and should not feed memory.

### `cli/main.py` wiring

```python
from picoclaw.concurrency.queue import LANE_MEMORY
from picoclaw.memory.extractor import MemoryExtractor

# Set LANE_MEMORY concurrency
LaneQueue.set_lane_concurrency(LANE_MEMORY, 1)

# Resize shared executor (+1 for LANE_MEMORY)
total_workers = 1 + 1 + 1 + 1 + config.spawn_max_global + config.spawn_max_global + 8
LaneQueue.resize_shared_executor(max(32, total_workers))

# Wire extractor
if config.memory_auto_extract:
    memory_extractor = MemoryExtractor(
        provider=provider,
        memory_store=memory_store,
        model=config.memory_extract_model,
        dedup_threshold=config.memory_dedup_threshold,
    )
    router.set_memory_extractor(memory_extractor)
```

## Error Handling

All errors inside `MemoryExtractor.extract_and_save` are caught at the outermost level:

```python
except Exception as exc:
    logger.warning("Auto memory extraction failed: %s", exc)
    return []
```

This guarantees extraction never affects the user experience or the main request path.

## Testing

| Test | Type | File |
|------|------|------|
| `test_extractor_saves_facts` | Unit | `tests/test_auto_memory.py` |
| `test_extractor_deduplicates` | Unit | `tests/test_auto_memory.py` |
| `test_extractor_skips_commands` | Unit | `tests/test_auto_memory.py` |
| `test_extractor_handles_bad_json` | Unit | `tests/test_auto_memory.py` |
| `test_extractor_handles_exception` | Unit | `tests/test_auto_memory.py` |
| `test_router_fires_extraction_after_turn` | Integration | `tests/test_auto_memory.py` |
| `test_router_skips_extraction_for_announce` | Integration | `tests/test_auto_memory.py` |

## Non-Goals

- No extraction from child agent (`_route_announce`) turns.
- No UI to view "automatically extracted" vs "manually saved" memories — all memories look the same in `/memories`.
- No real-time streaming of extracted facts to the user.
- No per-category filtering at extraction time (all four categories are always extracted if present).
