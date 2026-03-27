# Sessions & Context Guard Design

## Overview

Implement a full session management system for PicoClaw, providing conversation persistence, multi-project isolation, and context overflow handling. Based on [claw0 s03_sessions](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s03_sessions.md).

## Requirements

| Requirement | Decision |
|-------------|----------|
| Use case | Full session system (persistence, multi-project, context management) |
| Storage location | Configurable, default `.picoclaw/sessions/`, override via `PICOCLAW_SESSIONS_DIR` |
| Overflow handling | 3-stage: normal → truncate tool results → LLM compaction |
| REPL commands | `/new`, `/switch`, `/list`, `/context`, `/compact`, `/delete`, `/rename`, `/export`, `/help` |
| Token counting | Provider-specific APIs (Anthropic, tiktoken for OpenAI) + heuristic fallback |

## Architecture

```
User Input
    │
    ▼
CommandHandler.parse()  ──► /command? ──► Execute command, return
    │                            │
    │ (normal input)             │
    ▼                            │
SessionStore.load_session()      │
    │                            │
    ▼                            │
AgentLoop.run()                  │
    │                            │
    ▼                            │
ContextGuard.guard_api_call()    │
    │                            │
    ├── Attempt 0: normal call   │
    │       │                    │
    │   overflow? ──no──► success│
    │       │yes                 │
    ├── Attempt 1: truncate      │
    │       │                    │
    │   overflow? ──no──► success│
    │       │yes                 │
    ├── Attempt 2: compact       │
    │       │                    │
    │   overflow? ──yes──► raise │
    │                            │
    ▼                            │
SessionStore.save_turn()         │
    │                            │
    ▼                            │
Print response ◄─────────────────┘
```

### File Layout

```
.picoclaw/sessions/
├── index.json              # Session metadata index
├── {session_id}.jsonl      # Session conversation log
└── ...
```

### Components

| Component | File | Responsibility |
|-----------|------|----------------|
| `SessionStore` | `sessions/store.py` | JSONL persistence, load/save, rebuild history |
| `ContextGuard` | `sessions/guard.py` | Wrap API calls, handle overflow with 3-stage retry |
| `TokenCounter` | `sessions/tokens.py` | Provider-specific token counting |
| `CommandHandler` | `sessions/commands.py` | Parse and execute `/commands` |

## Component Designs

### SessionStore

JSONL-based persistence with append-only writes and replay on read.

#### JSONL Record Types

Records are stored in a flat format that maps directly to PicoClaw's `Message` dataclass:

```python
# User message
{"type": "user", "content": "Hello", "ts": 1710924000}

# Assistant message with optional tool_calls
{"type": "assistant", "content": "Hi!", "tool_calls": [
    {"id": "call_123", "name": "shell", "arguments": {"command": "ls"}}
], "ts": 1710924001}

# Tool result (role="tool" in Message)
{"type": "tool_result", "tool_call_id": "call_123", "content": "file1.txt\nfile2.py", "is_error": false, "ts": 1710924003}

# System (stored once at session creation)
{"type": "system", "content": "You are a helpful assistant...", "ts": 1710924000}

# Compaction marker (replaces old messages with summary)
{"type": "compaction", "summary": "User asked about...", "messages_replaced": 12, "ts": 1710924100}
```

Note: Tool calls are stored inline with the assistant message (in `tool_calls` array),
not as separate records. This matches the `Message` dataclass structure and simplifies
rebuild logic.

#### Session Index (`index.json`)

```python
{
  "current": "abc123",  # Active session ID
  "sessions": {
    "abc123": {
      "name": "my-project",
      "created_at": 1710924000,
      "updated_at": 1710925000,
      "message_count": 24
    }
  }
}
```

#### Interface

```python
class SessionStore:
    def __init__(self, sessions_dir: Path):
        """Initialize with sessions directory path."""
        self._persisted_count: int = 0  # Track how many messages are already saved
    
    # Session management
    def create_session(self, name: str | None = None) -> str:
        """Create new session, return session_id."""
    
    def switch_session(self, name_or_id: str) -> str:
        """Switch to session by name prefix or ID."""
    
    def list_sessions(self) -> list[SessionInfo]:
        """List all sessions with metadata."""
    
    def delete_session(self, name_or_id: str) -> bool:
        """Delete a session."""
    
    def rename_session(self, new_name: str) -> bool:
        """Rename current session."""
    
    def export_session(self, name_or_id: str | None = None, format: str = "markdown") -> str:
        """Export session to readable format. Defaults to current session."""
    
    # Message persistence
    def load_session(self, session_id: str) -> list[Message]:
        """Load and rebuild messages from JSONL. Sets _persisted_count."""
    
    def save_turn(self, messages: list[Message]) -> None:
        """Append only NEW messages (after _persisted_count) to current session.
        
        Compares len(messages) with _persisted_count to determine which
        messages are new and need to be appended to the JSONL file.
        Updates _persisted_count after saving.
        """
    
    def get_current_session(self) -> str | None:
        """Get current active session ID."""
```

#### Incremental Persistence

To avoid data loss on crashes and prevent duplicate writes:

```python
def save_turn(self, messages: list[Message]) -> None:
    """Append only new messages since last save."""
    new_messages = messages[self._persisted_count:]
    if not new_messages:
        return
    
    with open(self._session_path, "a") as f:
        for msg in new_messages:
            record = self._message_to_record(msg)
            f.write(json.dumps(record) + "\n")
    
    self._persisted_count = len(messages)
    self._update_index()
```

#### Rebuild Logic

The `_rebuild_history()` method converts flat JSONL records back to PicoClaw's `Message` format:
- Consecutive tool results merged into proper structure
- Compaction markers replaced with summary messages
- Timestamps preserved for ordering

### TokenCounter

Provider-specific token counting with fallback.

#### Interface

```python
class TokenCounter:
    def __init__(self, provider: str, model: str):
        """Initialize with provider and model info."""
    
    def count_messages(self, messages: list[Message]) -> int:
        """Count tokens in a list of messages."""
    
    def count_text(self, text: str) -> int:
        """Count tokens in raw text."""
    
    def get_context_limit(self) -> int:
        """Get max context window for current model."""
```

#### Provider Strategy

| Provider | Method | Fallback |
|----------|--------|----------|
| Anthropic | `client.messages.count_tokens()` (requires full messages payload) | Heuristic |
| OpenAI | `tiktoken` library (encode and count) | Heuristic |
| Other | Heuristic (`len(text) // 4`) | — |

Note: Anthropic's `count_tokens()` API requires the full messages structure, not just text.
The `count_messages()` method handles this by converting `Message` objects to the
provider-specific format before counting.

#### Model Context Limits

```python
CONTEXT_LIMITS = {
    # Anthropic
    "claude-sonnet-4-20250514": 200_000,
    "claude-3-5-sonnet": 200_000,
    "claude-3-opus": 200_000,
    
    # OpenAI
    "gpt-4o": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    
    # Default fallback
    "default": 100_000,
}
```

### ContextGuard

Wrap API calls with 3-stage overflow handling.

#### Interface

```python
class ContextGuard:
    def __init__(self, token_counter: TokenCounter, provider: LLMProvider):
        """Initialize with token counter and provider for compaction."""
    
    def guard_api_call(
        self,
        messages: list[Message],
        api_call: Callable[[list[Message]], str],
        max_retries: int = 2,
    ) -> str:
        """Execute API call with overflow protection.
        
        The api_call receives the (possibly modified) messages list and returns
        the response string. This allows ContextGuard to modify messages
        (truncate/compact) between retry attempts.
        """
    
    def compact_history(self, messages: list[Message]) -> list[Message]:
        """Compress old messages via LLM summary."""
    
    def get_context_usage(self, messages: list[Message]) -> ContextUsage:
        """Return current token usage and limit."""
```

#### Overflow Detection

ContextGuard detects overflow in two ways:

1. **Pre-check**: Before calling the API, estimate token count. If it exceeds 90% of context limit, proactively truncate/compact.

2. **Catch provider errors**: Wrap API calls and catch provider-specific overflow errors:
   - Anthropic: `anthropic.BadRequestError` with "context" or "token" in message
   - OpenAI: `openai.BadRequestError` with "context_length_exceeded" code

```python
def _is_overflow_error(self, exc: Exception) -> bool:
    """Check if exception indicates context overflow."""
    error_str = str(exc).lower()
    return "context" in error_str or "token" in error_str or "length" in error_str
```

#### 3-Stage Overflow Handling

```
Attempt 0: Normal API call
    │
    └── Overflow detected? ──no──► Success, return response
            │yes
            ▼
Attempt 1: Truncate large tool results (>5000 chars → first 2000 + "...[truncated]")
    │
    └── Overflow detected? ──no──► Success, update messages, return
            │yes
            ▼
Attempt 2: Compact history via LLM summary
    │
    └── Overflow detected? ──no──► Success, update messages, return
            │yes
            ▼
        Raise ContextOverflowError (unrecoverable)
```

#### Compaction Strategy

```python
def compact_history(self, messages: list[Message]) -> list[Message]:
    # Skip system message if present
    start_idx = 1 if messages and messages[0].role == "system" else 0
    system_msg = messages[0] if start_idx == 1 else None
    
    working_messages = messages[start_idx:]
    
    # Keep recent 20% of messages (minimum 4)
    keep_count = max(4, int(len(working_messages) * 0.2))
    
    # Compress oldest 50% (minimum 2)
    compress_count = max(2, int(len(working_messages) * 0.5))
    compress_count = min(compress_count, len(working_messages) - keep_count)
    
    # Serialize old messages to text
    old_text = self._serialize_for_summary(working_messages[:compress_count])
    
    # Ask LLM to summarize
    summary = self._generate_summary(old_text)
    
    # Build result ensuring valid message alternation
    # Summary is injected as a system-style context, not as user message
    recent = working_messages[compress_count:]
    
    result = []
    if system_msg:
        # Append summary to system message
        result.append(Message(
            role="system",
            content=f"{system_msg.content}\n\n[Previous conversation summary]\n{summary}"
        ))
    else:
        # Create system message with summary
        result.append(Message(
            role="system", 
            content=f"[Previous conversation summary]\n{summary}"
        ))
    
    result.extend(recent)
    return result
```

Note: The summary is injected into the system message rather than as a user/assistant
pair to avoid breaking the alternating message pattern required by providers.

#### ContextUsage Dataclass

```python
@dataclass
class ContextUsage:
    used_tokens: int
    max_tokens: int
    percentage: float
    
    def display(self) -> str:
        """Return formatted string like: ~1,234 / 200,000 tokens (0.6%)"""
```

### CommandHandler

Parse and execute REPL `/commands`.

#### Supported Commands

| Command | Description | Example |
|---------|-------------|---------|
| `/new [name]` | Create new session | `/new my-project` |
| `/switch <name>` | Switch to session (prefix match) | `/switch my-p` |
| `/list` | List all sessions | `/list` |
| `/context` | Show context usage | `/context` |
| `/compact` | Manually compact history | `/compact` |
| `/delete <name>` | Delete a session | `/delete old-session` |
| `/rename <new>` | Rename current session | `/rename better-name` |
| `/export [format]` | Export session | `/export markdown` |
| `/help` | Show available commands | `/help` |

#### Interface

```python
@dataclass
class CommandResult:
    handled: bool           # Was this a command?
    output: str | None      # Message to display
    should_exit: bool       # Should CLI exit?
    new_messages: list[Message] | None = None  # New messages to load (for /switch)

class CommandHandler:
    def __init__(self, store: SessionStore, guard: ContextGuard, messages: list[Message]):
        """Initialize with session store, context guard, and reference to agent messages.
        
        The messages list is passed by reference, allowing CommandHandler to
        modify it directly for commands like /switch that need to reload history.
        """
        self.store = store
        self.guard = guard
        self.messages = messages  # Reference to AgentLoop.messages
    
    def parse(self, user_input: str) -> CommandResult:
        """Parse input, execute if command, return result."""
```

Note: CommandHandler holds a reference to the agent's messages list, allowing
`/switch` to clear and reload messages without the CLI needing special handling.

#### Context Display Format

```
/context
Context usage: ~1,234 / 200,000 tokens
[####--------------------------] 0.6%
```

#### Export Formats

- **markdown** (default): Human-readable conversation with timestamps
- **json**: Raw JSONL records for programmatic use

## Integration

### File Structure

```
picoclaw/
├── sessions/
│   ├── __init__.py      # Exports: SessionStore, ContextGuard, TokenCounter, CommandHandler
│   ├── store.py         # SessionStore class
│   ├── guard.py         # ContextGuard class
│   ├── tokens.py        # TokenCounter class
│   ├── commands.py      # CommandHandler class
│   └── errors.py        # Session-related exceptions
├── core/
│   ├── loop.py          # AgentLoop (modified to accept session store)
│   └── config.py        # Config (add sessions_dir field)
└── cli/
    └── main.py          # CLI (integrate session components)
```

### Config Changes

```python
# picoclaw/core/config.py
@dataclass
class Config:
    # ... existing fields ...
    sessions_dir: str | None = None  # Default: .picoclaw/sessions/
    
    def _load_from_env(self) -> None:
        # ... existing ...
        if sessions := os.getenv("PICOCLAW_SESSIONS_DIR"):
            self.sessions_dir = sessions
```

### CLI Integration

```python
# picoclaw/cli/main.py (simplified)
def main() -> int:
    config = Config.load()
    
    # Initialize sessions
    sessions_dir = Path(config.sessions_dir or ".picoclaw/sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    
    store = SessionStore(sessions_dir)
    token_counter = TokenCounter(config.provider, config.model)
    
    provider = create_provider(config)
    guard = ContextGuard(token_counter, provider)
    
    # Load or create session
    session_id = store.get_current_session()
    if not session_id:
        session_id = store.create_session("default")
    
    agent = AgentLoop(config, provider)
    agent.messages = store.load_session(session_id)
    
    # CommandHandler gets reference to agent.messages
    commands = CommandHandler(store, guard, agent.messages)
    
    # Register tools...
    
    while True:
        user_input = Prompt.ask("[cyan]You[/cyan]")
        
        # Check for commands first
        result = commands.parse(user_input)
        if result.handled:
            if result.output:
                console.print(result.output)
            if result.new_messages is not None:
                # /switch command loaded new session
                agent.messages.clear()
                agent.messages.extend(result.new_messages)
            if result.should_exit:
                break
            continue
        
        # Normal conversation with context guard
        def run_agent(msgs):
            agent.messages = msgs
            return agent.run(user_input, confirm_callback=confirm)
        
        response = guard.guard_api_call(agent.messages, run_agent)
        
        # Save turn to session
        store.save_turn(agent.messages)
        
        console.print(f"[green]Assistant[/green]: {response}")
```

### Dependencies

Add to `pyproject.toml`:
```toml
dependencies = [
    # ... existing ...
    "tiktoken>=0.7.0",  # For OpenAI token counting
]
```

## Error Handling

### Error Types

```python
# picoclaw/sessions/errors.py
class SessionError(Exception):
    """Base class for session errors."""

class SessionNotFoundError(SessionError):
    """Session does not exist."""

class ContextOverflowError(SessionError):
    """Context window exceeded after all recovery attempts."""

class CompactionError(SessionError):
    """Failed to compact history."""
```

### Error Handling Strategy

| Scenario | Handling |
|----------|----------|
| Session file corrupted | Log warning, skip bad lines, continue with valid records |
| Session not found | Raise `SessionNotFoundError`, CLI shows friendly message |
| Context overflow (unrecoverable) | Raise `ContextOverflowError`, suggest `/compact` or `/new` |
| Compaction LLM call fails | Retry once, then raise `CompactionError` |
| Token counting fails | Fall back to heuristic, log warning |
| JSONL write fails | Raise immediately (data loss risk) |

## Testing Strategy

| Component | Test Focus | Test Count |
|-----------|------------|------------|
| `SessionStore` | JSONL read/write, rebuild logic, index management | ~10 |
| `TokenCounter` | Provider-specific counting, fallback behavior | ~6 |
| `ContextGuard` | 3-stage retry, truncation, compaction | ~8 |
| `CommandHandler` | Command parsing, prefix matching, error messages | ~12 |
| **Integration** | Full flow: create → chat → overflow → compact → export | ~5 |

### Test Files

```
tests/
├── test_session_store.py
├── test_token_counter.py
├── test_context_guard.py
├── test_commands.py
└── test_session_integration.py
```

## Success Criteria

1. Sessions persist across CLI restarts
2. `/new`, `/switch`, `/list` commands work correctly
3. Context overflow triggers 3-stage recovery
4. `/context` shows accurate token usage
5. `/compact` manually compresses history
6. `/export` produces readable markdown
7. All tests pass
