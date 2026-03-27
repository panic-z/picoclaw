# Internal Delegation: `sessions_spawn`

## Overview

Add async agent-to-agent delegation to PicoClaw. A parent agent can spawn a child agent to handle a sub-task via the `sessions_spawn` tool. The child runs in its own isolated session on a dedicated concurrency lane, and upon completion announces its result back to the parent by triggering a new parent turn.

Inspired by OpenClaw's `sessions_spawn` model: always async, hierarchical session keys, isolated child sessions, announce-based result delivery.

## Requirements

| Requirement | Decision |
|-------------|----------|
| Delegation model | Parent spawns child for sub-task, async (non-blocking) |
| Result delivery | Child announces result by triggering a new parent turn |
| Child tool access | Restricted by default; parent can grant extras at spawn time |
| Nesting | Configurable depth (default 2, max 5) |
| Concurrency | Configurable (default 5/parent, 8 global) |
| Result content | Child summarizes its work + final answer before announcing |

## Architecture

### Approach: Tool-Only

No new routing abstractions or orchestrator modules. The feature is implemented as:

1. A `SpawnManager` class tracking active spawns and enforcing limits
2. A `SessionsSpawnTool` built-in tool exposing spawn to the LLM
3. An `Announcer` that injects child results back into the parent session

All three reuse existing infrastructure: `AgentLoop`, `AgentManager`, `SessionStore`, `CommandQueue` (lane queue), and the delivery system.

### Data Flow

```
Parent LLM calls sessions_spawn(task="research X", agent_id="researcher")
    |
    v
SessionsSpawnTool.execute()
    |-- validates limits via SpawnManager
    |-- creates SpawnRecord (status=pending)
    |-- enqueues child work on LANE_SUBAGENT via CommandQueue
    |-- returns { status: "accepted", run_id, child_session_key }
    |
    v (async, on subagent lane)
Child work function:
    |-- creates dedicated SessionStore instance for child
    |-- AgentManager.create_child_loop(agent_id, filtered_tools)
    |-- agent.run(task, confirm_callback=lambda _: True)
    |-- summary pass: raw provider.chat() call (not persisted)
    |-- SpawnManager.on_complete(run_id, summary)
    |
    v
Announcer.announce()
    |-- builds synthetic InboundMessage (channel="internal", target_session_key=parent_key)
    |-- submits to Gateway.submit() (reuses delivery pipeline)
    |
    v (serialized with normal user messages on LANE_MAIN)
Gateway.submit() -> Router.route()
    |-- detects target_session_key, skips binding resolution + command handler
    |-- extracts agent_id from session key
    |-- loads parent session, runs parent AgentLoop with announce as input
    |-- Gateway delivers response to user via delivery queue
```

## Components

### SpawnRecord

```python
@dataclass
class SpawnRecord:
    run_id: str                # UUID
    parent_session_key: str
    child_session_key: str     # "{parent_key}:subagent:{run_id}"
    agent_id: str
    task: str
    status: str                # pending | running | completed | failed | timed_out
    depth: int                 # 1 = direct child, 2 = grandchild, etc.
    created_at: datetime
    timeout_seconds: int | None
    result: str | None         # summary + final answer once done
```

### SpawnManager

Thread-safe registry of active spawns. Responsibilities:

- **Spawn creation:** Validates concurrency limits (per-parent and global), computes depth from session key hierarchy, creates `SpawnRecord`, sets timeout timer if configured.
- **Depth computation:** Counts `:subagent:` segments in session key. `agent:luna:cli:user1` = depth 0. `agent:luna:cli:user1:subagent:abc` = depth 1.
- **Completion callback:** `on_complete(run_id, result)` updates record status and triggers the `Announcer`.
- **Timeout handling:** `threading.Timer` fires if child doesn't complete in time. Sets status to `timed_out` and announces with partial result. The child thread continues running (Python threads cannot be interrupted), but its result is discarded on arrival via a `_cancelled` flag — `on_complete` checks this flag and no-ops if already timed out.
- **Cleanup:** Lazy cleanup — on each `spawn()` call, prune records that completed/failed/timed_out more than 60 minutes ago. No background thread needed. Sessions remain in `SessionStore` for inspection.
- **Announcer wiring:** `SpawnManager` holds a reference to `Announcer`, set via `set_announcer()` after construction to break the circular dependency (SpawnManager → Announcer → Gateway → Router, all wired in `cli/main.py`).

```python
class SpawnManager:
    def __init__(self, max_per_parent: int, max_global: int, max_depth: int): ...
    def set_announcer(self, announcer: "Announcer") -> None: ...
    def spawn(self, parent_session_key: str, agent_id: str, task: str,
              timeout_seconds: int | None = 300) -> SpawnRecord: ...
    def get_active(self, parent_session_key: str) -> list[SpawnRecord]: ...
    def on_complete(self, run_id: str, result: str) -> None: ...
    def on_failed(self, run_id: str, error: str) -> None: ...
    def current_depth(self, session_key: str) -> int: ...
```

### SessionsSpawnTool

Class-based tool (extends `Tool`) since it needs references to `SpawnManager`, `AgentManager`, and `CommandQueue`.

**Registration:** Because `_collect_builtin_tools()` only discovers `FunctionTool` instances, `SessionsSpawnTool` is registered manually in `cli/main.py` after `discover_tools()` by calling `registry.register(spawn_tool_instance)` and appending it to the tools list passed to `Router`.

```python
class SessionsSpawnTool(Tool):
    name = "sessions_spawn"
    safety_level = SafetyLevel.MODERATE

    parameters:
        task: str                  # required - instruction for the child
        agent_id: str | None       # optional - defaults to parent's agent
        extra_tools: list[str]     # optional - additional tool names beyond safe defaults
        timeout_seconds: int       # optional - hard abort, default 300

    returns:
        { "status": "accepted", "run_id": "...", "child_session_key": "..." }
        or
        { "status": "rejected", "reason": "..." }
```

The tool also receives `parent_session_key` as injected context (set on the tool instance by the Router before each turn, similar to how `channel` is passed to `AgentLoop`).

**Default child tool allowlist:** `read_file`, `write_file`, `edit_file`, `list_directory`, `fetch_url`, `web_search`.

**Tool grant rules:**
- `extra_tools` values are validated against the parent's available tools (can't grant what parent doesn't have)
- `sessions_spawn` is automatically added if `current_depth < max_depth` (orchestrator pattern)
- `shell` is never in the default set but can be granted via `extra_tools`
- Spawn-time filtering takes precedence over `AgentConfig.tools`. The `AgentConfig.tools` field controls what tools an agent gets when acting as a primary agent; when acting as a spawned child, the spawn-time allowlist (defaults + extra_tools) is used instead.

**Execution flow:**
1. Validate limits via `SpawnManager`
2. Create `SpawnRecord`
3. Build child work function (closure capturing agent_id, task, filtered tools)
4. Enqueue on `LANE_SUBAGENT` via `CommandQueue`
5. Return immediately

### Child Work Function

The closure enqueued on `LANE_SUBAGENT`:

```python
def child_work():
    # 1. Create dedicated SessionStore for child (separate subdir, own index.json)
    child_store = SessionStore(sessions_dir / "subagent")
    child_session_id = child_store.get_or_create_session(child_session_key)
    child_store.load_session(child_session_id)  # ensures _current_path is set

    # 2. Create AgentLoop with minimal prompt (no PromptBuilder)
    agent_loop = AgentLoop(
        config=child_config,           # safety_mode=YOLO (auto-approve all tools)
        provider=provider,
        prompt_builder=None,           # no PromptBuilder — minimal system prompt only
        agent_id=agent_id,
        channel="internal",
    )
    # Register only filtered tools
    for tool in filtered_tools:
        agent_loop.register_tool(tool)

    # 3. Run with auto-approve callback
    response = agent_loop.run(task, confirm_callback=lambda _: True)

    # 4. Summary pass — raw provider.chat(), not persisted to child session
    summary_messages = [
        Message(role="system", content="Summarize the work you just completed."),
        Message(role="user", content=f"Original task: {task}\n\nYour response: {response}\n\nSummarize what you did and your final answer in 2-3 paragraphs."),
    ]
    summary_response = provider.chat(summary_messages, tools=[])
    result = summary_response.content

    # 5. Persist child session, announce result
    child_store.save_turn(agent_loop.messages)
    spawn_manager.on_complete(run_id, result)
```

**Key decisions:**
- Child uses `safety_mode=YOLO` so tool calls don't block waiting for user confirmation on a background thread. The tool allowlist provides safety — only pre-approved tools are available.
- `prompt_builder=None` ensures no memory recall, heartbeat, or bootstrap files. The system prompt is set directly on `child_config.system_prompt`.
- Each child gets its own `SessionStore` instance pointing at a **separate subdirectory** (`sessions_dir / "subagent"`) with its own `index.json`. This avoids both in-memory state mutation (parent's `_current_session_id` / `_history`) and `index.json` write contention — `SessionStore` uses a per-instance `threading.Lock` that doesn't protect cross-instance file writes.
- Summary pass uses raw `provider.chat()` so the summary prompt/response is not appended to the child's persisted session history. If the summary `provider.chat()` call fails (rate limit, network error), fall back to using the raw `response` from `agent.run()` as the result.

### Announcer

Builds the synthetic inbound message and submits it via `Gateway.submit()`, which handles both routing and delivery to the user.

```python
class Announcer:
    def __init__(self, gateway: Gateway): ...

    def announce(self, record: SpawnRecord) -> None:
        # Build announce text
        text = (
            f"[Delegation result from {record.agent_id} (run_id: {record.run_id})]\n"
            f"Task: {record.task}\n"
            f"Status: {record.status}\n\n"
            f"{record.result}"
        )
        # Create synthetic InboundMessage
        msg = InboundMessage(
            text=text,
            sender_id="system",
            channel="internal",
            account_id="system",
            peer_id=f"subagent:{record.run_id}",
            target_session_key=record.parent_session_key,
        )
        # Gateway.submit() handles LANE_MAIN enqueue + delivery
        self.gateway.submit(msg)
```

**Circular dependency resolution:** `Announcer` depends on `Gateway`, not `Router`. `SpawnManager` depends on `Announcer` via `set_announcer()` (late binding). All wiring happens in `cli/main.py`:
1. Create `SpawnManager`
2. Create `Gateway` (needs `Router`)
3. Create `Announcer` (needs `Gateway`)
4. Call `spawn_manager.set_announcer(announcer)`
5. Create `SessionsSpawnTool` (needs `SpawnManager`, `AgentManager`, `CommandQueue`)

**Delivery to user:** `Gateway.submit()` already handles the full pipeline: enqueue on `LANE_MAIN` → `Router.route()` → resolve output channel → `DeliveryQueue.enqueue()`. The parent agent's response to the announce message flows through the same delivery path as any normal response.

### Router Changes

The `Router.route()` method needs a targeted bypass when `target_session_key` is set. This is more than 4 lines — roughly 15 lines of new code:

```python
def route(self, inbound: InboundMessage) -> str:
    # NEW: bypass for internal delegation announces
    if inbound.target_session_key:
        return self._route_announce(inbound)

    # ... existing route logic unchanged ...

def _route_announce(self, inbound: InboundMessage) -> str:
    """Route an announce message directly to a parent session."""
    session_key = inbound.target_session_key

    # Extract agent_id from session key using routing.session_key helper
    agent_id = parse_agent_id(session_key)  # extracts from "agent:{id}:..." format

    session_id = self._store.get_or_create_session(session_key)
    messages = self._store.load_session(session_id)

    # Skip command handler — announce text should not be parsed as /commands

    agent = self._agent_manager.create_agent_loop(
        agent_id, self._tools, channel="internal"
    )
    if messages:
        agent.messages = messages
    response = agent.run(inbound.text)

    self._store.save_turn(agent.messages)
    return response
```

**Note:** `_route_announce` uses the main `SessionStore` instance (same as normal routing), which is safe because announce messages are serialized on `LANE_MAIN` — only one message processes at a time on this lane, so there's no concurrent mutation of the parent's session state. The child uses its own `SessionStore` instance (see Child Work Function above).

### Gateway Changes

`Gateway._resolve_output()` needs to handle the `"internal"` channel. When an announce triggers a parent turn and the parent responds, the response should go to the user's original channel:

```python
def _resolve_output(self, message: InboundMessage) -> tuple:
    if message.channel in ("heartbeat", "cron", "internal"):
        channel = self._channels.get(self._output_channel)
        return channel, "system"
    channel = self._channels.get(message.channel)
    return channel, message.peer_id
```

This is a 1-line change (add `"internal"` to the existing tuple).

### Child Session Lifecycle

**Session creation:** Each child gets a dedicated `SessionStore` instance pointing at the same `sessions_dir`. The child session has a hierarchical key and is persisted to its own JSONL file, independent of the parent's file.

**System prompt:** Minimal — no `PromptBuilder`:
- Agent personality from `AgentConfig.system_prompt()`
- Preamble: `"You are a sub-agent delegated a specific task. Complete it thoroughly, then provide your final answer."`
- No memory recall, no heartbeat context, no bootstrap files, no `TOOLS.md`

**Safety mode:** Child runs with `safety_mode=YOLO`. The tool allowlist provides the safety boundary — only pre-approved tools are registered.

**Summary pass:** After `agent.run(task)` completes, a raw `provider.chat()` call asks the child to summarize. This call is NOT persisted to the child session (not appended to `agent.messages`).

**Error handling:**
- `MaxIterationsError` → status `failed`, last assistant message from `agent.messages` as partial result
- Other exceptions → status `failed`, error string as result
- Timeout fires → status `timed_out`, `_cancelled` flag set on `SpawnRecord`. If child completes after timeout, `on_complete` checks `_cancelled` and no-ops. The partial result (if any) is whatever was available when the timer fired.

## File Changes

### New Files

| File | Purpose |
|------|---------|
| `picoclaw/spawning/__init__.py` | Exports `SpawnManager`, `SpawnRecord`, `Announcer` |
| `picoclaw/spawning/manager.py` | `SpawnManager`, `SpawnRecord`, concurrency enforcement, timeout timers |
| `picoclaw/spawning/announce.py` | `Announcer` — builds synthetic `InboundMessage`, submits via `Gateway` |
| `picoclaw/tools/builtin/spawning.py` | `SessionsSpawnTool` class |

### Modified Files

| File | Change |
|------|--------|
| `picoclaw/core/config.py` | Add `spawn_max_per_parent: int = 5`, `spawn_max_global: int = 8`, `spawn_max_depth: int = 2` with env var overrides |
| `picoclaw/channels/base.py` | Add optional `target_session_key: str \| None = None` to `InboundMessage` |
| `picoclaw/routing/router.py` | Add `_route_announce()` method (~15 lines); early return in `route()` when `target_session_key` is set |
| `picoclaw/routing/session_key.py` | Add `parse_agent_id(session_key) -> str` helper (extract agent_id from key format) |
| `picoclaw/gateway/server.py` | Add `"internal"` to the channel tuple in `_resolve_output()` (1-line change) |
| `picoclaw/concurrency/queue.py` | Add `LANE_SUBAGENT = "subagent"` constant |
| `picoclaw/cli/main.py` | Wire `SpawnManager`, `Announcer`; register `SessionsSpawnTool` manually via `registry.register()`; create subagent lane with configurable concurrency |

### No New Dependencies

Everything uses stdlib: `threading`, `uuid`, `dataclasses`, `datetime`, `Timer`.

## Configuration

Three new fields in `Config`, each with env var override:

| Config field | Env var | Default | Max |
|-------------|---------|---------|-----|
| `spawn_max_per_parent` | `PICOCLAW_SPAWN_MAX_PER_PARENT` | 5 | — |
| `spawn_max_global` | `PICOCLAW_SPAWN_MAX_GLOBAL` | 8 | — |
| `spawn_max_depth` | `PICOCLAW_SPAWN_MAX_DEPTH` | 2 | 5 |

The `LANE_SUBAGENT` concurrency is set to `spawn_max_global` so the lane can run up to that many children in parallel.

## Design Decisions Log

| Decision | Rationale |
|----------|-----------|
| Child gets own `SessionStore` instance in `sessions_dir/subagent/` | Parent's `SessionStore` has mutable in-memory state (`_current_session_id`, `_history`) and writes to `index.json`. Per-instance `threading.Lock` doesn't protect cross-instance file writes. Separate subdirectory gives full isolation. |
| Child runs `safety_mode=YOLO` | Child is on a background thread with no user interaction. Tool allowlist provides safety. Auto-approve callback (`lambda _: True`) as belt-and-suspenders. |
| `prompt_builder=None` for children | Children should not have memory recall, heartbeat, or bootstrap context. Minimal prompt keeps child focused and reduces token cost. |
| Summary via raw `provider.chat()` | Calling `agent.run()` again would append to session history, inflating the persisted transcript. Raw call keeps summary ephemeral. |
| Announcer uses `Gateway.submit()` not `Router.route()` directly | `Gateway.submit()` already handles LANE_MAIN enqueue + output channel resolution + delivery queue. Avoids reimplementing delivery logic. |
| `set_announcer()` late binding | Breaks circular dependency: SpawnManager → Announcer → Gateway → Router. All wired sequentially in `cli/main.py`. |
| Timeout doesn't kill child thread | Python threads can't be interrupted. Timer sets `_cancelled` flag; child result is discarded on arrival if already timed out. |
| No `sessions_spawn_status` tool in v1 | Parent just waits for the announce. Status introspection can be added later if agents need to poll. Keeps v1 simple. |
| Lazy cleanup of SpawnRecords | Prune on next `spawn()` call instead of background thread. Avoids additional thread overhead for a non-critical operation. |
| Spawn-time allowlist overrides `AgentConfig.tools` | `AgentConfig.tools` controls primary agent tool access. Spawned children use a separate, more restrictive allowlist determined at spawn time. |

## Testing Strategy

- **Unit tests** for `SpawnManager`: limit enforcement, depth computation from session keys, timeout behavior (timer fires → cancelled flag → on_complete no-ops), lazy cleanup, concurrent access under lock
- **Unit tests** for `SessionsSpawnTool`: parameter validation, rejection on limits, correct enqueue, extra_tools validation against parent tools
- **Unit tests** for `Announcer`: message format, correct `sender_id`/`target_session_key`, Gateway.submit() called
- **Unit tests** for `Router._route_announce()`: agent_id extraction from session key, command handler skipped, session loaded correctly
- **Integration test**: spawn a child with a mock LLM provider, verify: child session created, summary pass called, announce arrives on LANE_MAIN, parent turn triggered, response delivered
- **Edge cases**: max depth rejection, parent at capacity, global capacity, timeout mid-execution, child raises exception, child completes after timeout (discarded), nested spawn (depth 2)
