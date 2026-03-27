# Intelligence System Design

**Date:** 2026-03-20  
**Status:** Approved  
**Reference:** [claw0 s06_intelligence](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s06_intelligence.md)

> **Revision 1:** Fixed issues from spec review (agent_id propagation, channel parameter, command implementations, token counting, error handling).

## Overview

Implement a claw0-style intelligence system for PicoClaw with:
- 8-layer prompt assembly (rebuilt every turn)
- Bootstrap file loading with per-agent overrides
- Hierarchical memory with TF-IDF search and MMR re-ranking
- Skills discovery from SKILL.md files
- Auto-recall of relevant memories on each turn

## Architecture

```
    Startup                              Per-Turn
    =======                              ========

    BootstrapLoader                      User Input
    load IDENTITY.md, SOUL.md, ...           │
    per-file cap (20k tokens)                ▼
    total cap (150k tokens)             PromptBuilder.build()
         │                              ├─ Layer 1: Identity
         ▼                              ├─ Layer 2: Soul
    SkillsManager                       ├─ Layer 3: Tools
    scan directories for SKILL.md       ├─ Layer 4: Skills
    parse YAML frontmatter              ├─ Layer 5: Memory (evergreen + auto-recall)
    deduplicate by name                 ├─ Layer 6: Bootstrap
         │                              ├─ Layer 7: Runtime
         ▼                              └─ Layer 8: Channel
    MemoryStore                              │
    load MEMORY.md + daily JSONL             ▼
    TF-IDF index                        LLM API call
```

## File Structure

### New Modules

```
picoclaw/
├── bootstrap/
│   ├── __init__.py
│   └── loader.py           # BootstrapLoader
├── memory/
│   ├── __init__.py
│   ├── store.py            # MemoryStore
│   └── search.py           # TFIDFSearch
├── skills/
│   ├── __init__.py
│   ├── discovery.py        # SkillsManager
│   └── parser.py           # Skill dataclass, parse_skill()
└── core/
    └── prompt_builder.py   # PromptBuilder
```

### Modified Files

```
picoclaw/
├── core/
│   ├── config.py           # Add intelligence settings
│   └── loop.py             # Rebuild prompt each turn
├── agents/
│   └── manager.py          # Use PromptBuilder
├── sessions/
│   └── commands.py         # Add memory commands
└── cli/
    └── main.py             # Wire components
```

### User Data Structure

```
.picoclaw/
├── IDENTITY.md             # Global identity
├── SOUL.md                 # Global personality
├── TOOLS.md                # Tool usage guidelines
├── MEMORY.md               # Evergreen facts (manual)
├── BOOTSTRAP.md            # Project context
├── USER.md                 # User preferences
├── memory/
│   └── daily/
│       ├── 2026-03-20.jsonl
│       └── 2026-03-21.jsonl
├── skills/
│   ├── coding/
│   │   └── SKILL.md
│   └── writing/
│       └── SKILL.md
└── agents/
    └── luna/
        ├── IDENTITY.md     # Luna-specific (overrides global)
        ├── SOUL.md         # Luna-specific personality
        ├── MEMORY.md       # Luna-specific facts
        ├── memory/
        │   └── daily/
        │       └── 2026-03-20.jsonl
        └── skills/
            └── creative/
                └── SKILL.md
```

---

## Component Specifications

### 1. Bootstrap Loader

**Purpose:** Load markdown files at startup with token caps and per-agent overrides.

**Module:** `picoclaw/bootstrap/loader.py`

```python
class BootstrapLoader:
    """Load bootstrap files with hierarchical overrides."""
    
    BOOTSTRAP_FILES = [
        "IDENTITY.md",
        "SOUL.md", 
        "TOOLS.md",
        "MEMORY.md",
        "BOOTSTRAP.md",
        "USER.md",
    ]
    
    def __init__(
        self,
        base_dir: Path,
        per_file_cap: int = 20000,
        total_cap: int = 150000,
    ):
        self.base_dir = base_dir
        self.per_file_cap = per_file_cap
        self.total_cap = total_cap
        self._cache: dict[str, dict[str, str]] = {}
    
    def load(self, agent_id: str | None = None) -> dict[str, str]:
        """Load bootstrap files, merging global + agent-specific."""
        ...
    
    def get(self, filename: str, agent_id: str | None = None) -> str | None:
        """Get a specific bootstrap file content."""
        ...
    
    def reload(self) -> None:
        """Clear cache and reload all files."""
        ...
```

**Behavior:**
1. Load global files from `base_dir/`
2. Load per-agent files from `base_dir/agents/<agent_id>/`
3. Per-agent files override global files (same filename = replace)
4. Truncate each file to `per_file_cap` tokens (using simple word-based approximation: `len(text.split()) * 1.3`)
5. Truncate total to `total_cap` tokens
6. Cache results, reload on demand

**Token Counting:**
Use simple word-based approximation for portability (no external dependencies):
```python
def estimate_tokens(text: str) -> int:
    """Estimate token count. Words * 1.3 approximates most tokenizers."""
    return int(len(text.split()) * 1.3)
```

---

### 2. Memory System

**Purpose:** Store and search memories using TF-IDF + MMR.

**Modules:** `picoclaw/memory/store.py`, `picoclaw/memory/search.py`

#### Storage Format

**MEMORY.md (evergreen facts):**
```markdown
# Memory

## User Preferences
- User prefers Python over JavaScript
- User likes dark mode

## Project Context
- Working on PicoClaw, an AI agent framework
```

**Daily JSONL:**
```json
{"id": "mem_abc123", "timestamp": "2026-03-20T10:30:00", "text": "User's name is Alice", "source": "user", "agent_id": null}
{"id": "mem_def456", "timestamp": "2026-03-20T11:00:00", "text": "User is building a chatbot", "source": "agent", "agent_id": "luna"}
```

**Note:** Each memory has a unique `id` (format: `mem_<8-char-hex>`, e.g., `mem_a1b2c3d4`, generated via `uuid.uuid4().hex[:8]`) for deletion via `/forget`.

**Deletion:** When deleting a memory, the JSONL file is rewritten excluding the deleted entry. For performance with large files, consider soft-delete (adding `"deleted": true` field) in future iterations.

#### MemoryStore

```python
@dataclass
class MemoryResult:
    id: str
    text: str
    score: float
    source: str
    timestamp: datetime
    agent_id: str | None

class MemoryStore:
    """Hierarchical memory storage with TF-IDF search."""
    
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self._search = TFIDFSearch()
    
    def add(
        self,
        text: str,
        source: str = "user",
        agent_id: str | None = None,
    ) -> str:
        """Add memory to daily JSONL. Returns memory ID."""
        ...
    
    def delete(self, memory_id: str) -> bool:
        """Delete memory by ID. Returns True if found and deleted."""
        ...
    
    def search(
        self,
        query: str,
        agent_id: str | None = None,
        top_k: int = 5,
    ) -> list[MemoryResult]:
        """Search memories with TF-IDF + MMR."""
        ...
    
    def list_recent(
        self,
        agent_id: str | None = None,
        limit: int = 10,
    ) -> list[MemoryResult]:
        """List most recent memories."""
        ...
    
    def load_evergreen(self, agent_id: str | None = None) -> str:
        """Load MEMORY.md content."""
        ...
```

#### TFIDFSearch

```python
class TFIDFSearch:
    """TF-IDF search with MMR re-ranking."""
    
    def tokenize(self, text: str) -> list[str]:
        """Tokenize text into words."""
        ...
    
    def compute_tfidf(
        self,
        tokens: list[str],
        corpus: list[list[str]],
    ) -> dict[str, float]:
        """Compute TF-IDF vector for tokens."""
        ...
    
    def cosine_similarity(
        self,
        vec_a: dict[str, float],
        vec_b: dict[str, float],
    ) -> float:
        """Compute cosine similarity between vectors."""
        ...
    
    def search(
        self,
        query: str,
        documents: list[str],
        top_k: int = 10,
    ) -> list[tuple[int, float]]:
        """Search documents, return (index, score) pairs."""
        ...
    
    def mmr_rerank(
        self,
        results: list[tuple[int, float]],
        documents: list[str],
        lambda_: float = 0.7,
        top_k: int = 5,
    ) -> list[tuple[int, float]]:
        """Re-rank results using MMR for diversity."""
        ...
```

#### Search Pipeline

```
Query
  │
  ▼
Tokenize (lowercase, split on whitespace/punctuation, remove stopwords)
  │
  ▼
Load all memories (global + agent-specific)
  │
  ▼
Compute TF-IDF vectors
  │
  ▼
Rank by cosine similarity
  │
  ▼
Apply time decay: score *= exp(-decay_rate * age_days)
  - age_days = (now - timestamp).total_seconds() / 86400  (fractional days)
  - decay_rate = 0.01 (configurable, per day)
  - Example: 7-day-old memory: score *= exp(-0.01 * 7) = 0.93
  │
  ▼
MMR re-rank for diversity (lambda=0.7)
  │
  ▼
Return top-k results
```

**Note on "session" memory:** The hierarchical search covers global and per-agent memories. Current conversation context is already in the message history, not in the memory store. "Session" in the original design referred to this existing behavior.

---

### 3. Skills System

**Purpose:** Discover and parse SKILL.md files.

**Modules:** `picoclaw/skills/discovery.py`, `picoclaw/skills/parser.py`

#### SKILL.md Format

```markdown
---
name: coding-assistant
description: Help with programming tasks
triggers:
  - code
  - programming
  - debug
---

# Coding Assistant

When helping with code:
1. Ask clarifying questions about requirements
2. Write clean, documented code
3. Explain your approach
```

#### Skill Dataclass

```python
@dataclass
class Skill:
    name: str
    description: str
    triggers: list[str]
    content: str
    path: Path

def parse_skill(path: Path) -> Skill | None:
    """Parse SKILL.md file with YAML frontmatter.
    
    Returns None if:
    - File doesn't exist or can't be read
    - No YAML frontmatter (must start with ---)
    - Missing required fields (name)
    - Invalid YAML syntax
    
    Logs warning for malformed files but doesn't raise.
    """
    ...
```

#### SkillsManager

```python
class SkillsManager:
    """Discover and manage skills."""
    
    def __init__(self, skill_dirs: list[Path]):
        self.skill_dirs = skill_dirs
        self._skills: dict[str, Skill] = {}
    
    def discover(self) -> list[Skill]:
        """Scan directories for SKILL.md files."""
        ...
    
    def get_skills_for_agent(
        self,
        agent_id: str | None = None,
    ) -> list[Skill]:
        """Get skills, including agent-specific overrides."""
        ...
    
    def build_skills_block(
        self,
        agent_id: str | None = None,
    ) -> str:
        """Build skills section for prompt."""
        ...
```

**Behavior:**
1. Scan configured directories recursively for `SKILL.md`
2. Parse YAML frontmatter + markdown content
3. Deduplicate by name (later directories override earlier)
4. Per-agent skills override global skills
5. Cache at startup, rescan on demand

**Note on triggers:** The `triggers` field is metadata for future use (e.g., auto-activation based on user message keywords). For initial implementation, all discovered skills are included in the prompt. Trigger-based filtering can be added later.

---

### 4. Prompt Builder (8-Layer Assembly)

**Purpose:** Assemble system prompt from 8 layers, rebuilt every turn.

**Module:** `picoclaw/core/prompt_builder.py`

```python
class PromptBuilder:
    """Build 8-layer system prompts."""
    
    def __init__(
        self,
        bootstrap_loader: BootstrapLoader,
        memory_store: MemoryStore,
        skills_manager: SkillsManager,
    ):
        self.bootstrap = bootstrap_loader
        self.memory = memory_store
        self.skills = skills_manager
    
    def build(
        self,
        agent_id: str,
        channel: str,
        user_message: str,
        mode: str = "full",
    ) -> str:
        """Build system prompt with all 8 layers.
        
        Args:
            agent_id: The agent identifier for loading agent-specific files
            channel: The channel name (cli, feishu, gateway, etc.)
            user_message: Current user message for auto-recall search
            mode: "full" includes all layers, "minimal" skips memory/skills (for testing)
        """
        sections = []
        
        # Layer 1: Identity
        identity = self.bootstrap.get("IDENTITY.md", agent_id)
        sections.append(identity or "You are a helpful AI assistant.")
        
        # Layer 2: Soul (personality)
        if mode == "full":
            soul = self.bootstrap.get("SOUL.md", agent_id)
            if soul:
                sections.append(f"## Personality\n\n{soul}")
        
        # Layer 3: Tools guidance
        tools_md = self.bootstrap.get("TOOLS.md", agent_id)
        if tools_md:
            sections.append(f"## Tool Usage\n\n{tools_md}")
        
        # Layer 4: Skills
        if mode == "full":
            skills_block = self.skills.build_skills_block(agent_id)
            if skills_block:
                sections.append(f"## Skills\n\n{skills_block}")
        
        # Layer 5: Memory (evergreen + auto-recalled)
        if mode == "full":
            memory_section = self._build_memory_section(agent_id, user_message)
            if memory_section:
                sections.append(f"## Memory\n\n{memory_section}")
        
        # Layer 6: Bootstrap (remaining files)
        for name in ["BOOTSTRAP.md", "USER.md"]:
            content = self.bootstrap.get(name, agent_id)
            if content:
                title = name.replace(".md", "").title()
                sections.append(f"## {title}\n\n{content}")
        
        # Layer 7: Runtime context
        runtime = self._build_runtime_context(agent_id)
        sections.append(f"## Context\n\n{runtime}")
        
        # Layer 8: Channel hints
        sections.append(f"You are responding via {channel}.")
        
        return "\n\n".join(sections)
    
    def _build_memory_section(
        self,
        agent_id: str,
        user_message: str,
    ) -> str:
        """Build memory section with evergreen + recalled."""
        parts = []
        
        # Evergreen facts
        evergreen = self.memory.load_evergreen(agent_id)
        if evergreen:
            parts.append(f"### Evergreen\n{evergreen}")
        
        # Auto-recalled memories
        recalled = self.memory.search(user_message, agent_id, top_k=3)
        if recalled:
            recalled_text = "\n".join(f"- {r.text}" for r in recalled)
            parts.append(f"### Recalled\n{recalled_text}")
        
        return "\n\n".join(parts)
    
    def _build_runtime_context(self, agent_id: str) -> str:
        """Build runtime context section."""
        # Note: inline import is intentional to avoid circular imports
        from datetime import datetime
        return f"Agent: {agent_id} | Time: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
```

---

### 5. Slash Commands

**Purpose:** Manual memory control and debugging.

**Module:** `picoclaw/sessions/commands.py` (extend existing)

#### New Commands

| Command | Description |
|---------|-------------|
| `/remember <fact>` | Save a fact to memory (for current agent) |
| `/recall <query>` | Search memories manually |
| `/memories [n]` | List last n memories (default 10) |
| `/forget <id>` | Delete a memory by ID (e.g., `mem_abc123`) |
| `/skills` | List available skills |
| `/prompt` | Show assembled system prompt (debug) |
| `/bootstrap` | Show loaded bootstrap files (debug) |

#### Implementation

```python
class CommandHandler:
    def __init__(
        self,
        store,
        guard,
        messages,
        router=None,
        memory_store: MemoryStore | None = None,
        prompt_builder: PromptBuilder | None = None,
        skills_manager: SkillsManager | None = None,
        current_agent_id: str = "default",
    ):
        self.memory_store = memory_store
        self.prompt_builder = prompt_builder
        self.skills_manager = skills_manager
        self.current_agent_id = current_agent_id
        # ... existing init
    
    def _handle_remember(self, args: str) -> CommandResult:
        """Save fact to memory for current agent."""
        if not args:
            return CommandResult(True, "Usage: /remember <fact>")
        if not self.memory_store:
            return CommandResult(True, "Memory system not available.")
        memory_id = self.memory_store.add(args, source="user", agent_id=self.current_agent_id)
        return CommandResult(True, f"✓ Remembered ({memory_id}): {args}")
    
    def _handle_recall(self, args: str) -> CommandResult:
        """Search memories."""
        if not args:
            return CommandResult(True, "Usage: /recall <query>")
        if not self.memory_store:
            return CommandResult(True, "Memory system not available.")
        results = self.memory_store.search(args, agent_id=self.current_agent_id, top_k=5)
        if not results:
            return CommandResult(True, "No memories found.")
        output = "\n".join(
            f"- [{r.id}] [{r.score:.2f}] {r.text}" for r in results
        )
        return CommandResult(True, f"Found memories:\n{output}")
    
    def _handle_memories(self, args: str) -> CommandResult:
        """List recent memories."""
        if not self.memory_store:
            return CommandResult(True, "Memory system not available.")
        limit = int(args) if args.isdigit() else 10
        results = self.memory_store.list_recent(agent_id=self.current_agent_id, limit=limit)
        if not results:
            return CommandResult(True, "No memories found.")
        output = "\n".join(
            f"- [{r.id}] {r.timestamp.strftime('%Y-%m-%d %H:%M')} {r.text[:50]}..." 
            for r in results
        )
        return CommandResult(True, f"Recent memories:\n{output}")
    
    def _handle_forget(self, args: str) -> CommandResult:
        """Delete a memory by ID."""
        if not args:
            return CommandResult(True, "Usage: /forget <memory_id>")
        if not self.memory_store:
            return CommandResult(True, "Memory system not available.")
        if self.memory_store.delete(args):
            return CommandResult(True, f"✓ Deleted memory: {args}")
        return CommandResult(True, f"Memory not found: {args}")
    
    def _handle_skills(self, args: str) -> CommandResult:
        """List available skills."""
        if not self.skills_manager:
            return CommandResult(True, "Skills system not available.")
        skills = self.skills_manager.get_skills_for_agent(self.current_agent_id)
        if not skills:
            return CommandResult(True, "No skills found.")
        output = "\n".join(
            f"- {s.name}: {s.description}" for s in skills
        )
        return CommandResult(True, f"Available skills:\n{output}")
    
    def _handle_prompt(self, args: str) -> CommandResult:
        """Show current system prompt (debug)."""
        if not self.prompt_builder:
            return CommandResult(True, "Prompt builder not available.")
        prompt = self.prompt_builder.build(
            agent_id=self.current_agent_id,
            channel="cli",
            user_message="(debug)",
        )
        # Truncate for display
        display = prompt[:3000] + "..." if len(prompt) > 3000 else prompt
        return CommandResult(True, f"System prompt:\n{display}")
    
    def _handle_bootstrap(self, args: str) -> CommandResult:
        """Show loaded bootstrap files."""
        if not self.prompt_builder:
            return CommandResult(True, "Prompt builder not available.")
        files = self.prompt_builder.bootstrap.load(self.current_agent_id)
        if not files:
            return CommandResult(True, "No bootstrap files loaded.")
        output = "\n".join(
            f"- {name}: {len(content)} chars" for name, content in files.items()
        )
        return CommandResult(True, f"Bootstrap files:\n{output}")

# Command registration: Add to existing COMMANDS dict in commands.py
# COMMANDS = {
#     ...existing commands...
#     "remember": "_handle_remember",
#     "recall": "_handle_recall", 
#     "memories": "_handle_memories",
#     "forget": "_handle_forget",
#     "skills": "_handle_skills",
#     "prompt": "_handle_prompt",
#     "bootstrap": "_handle_bootstrap",
# }
```

---

### 6. Integration

**Purpose:** Wire all components together.

#### Config Additions

```python
# picoclaw/core/config.py
@dataclass
class Config:
    # ... existing fields
    
    # Intelligence settings
    bootstrap_dir: str = ".picoclaw"
    memory_dir: str = ".picoclaw"
    skills_dirs: list[str] = field(default_factory=lambda: [".picoclaw/skills"])
    memory_top_k: int = 3
    memory_decay_rate: float = 0.01
    per_file_token_cap: int = 20000
    total_token_cap: int = 150000
```

#### Modified Startup (`cli/main.py`)

```python
def main() -> int:
    config = Config.load()
    
    # Initialize intelligence components
    bootstrap_loader = BootstrapLoader(
        base_dir=Path(config.bootstrap_dir),
        per_file_cap=config.per_file_token_cap,
        total_cap=config.total_token_cap,
    )
    bootstrap_loader.load()
    
    memory_store = MemoryStore(base_dir=Path(config.memory_dir))
    
    skills_manager = SkillsManager(
        skill_dirs=[Path(d) for d in config.skills_dirs]
    )
    skills_manager.discover()
    
    prompt_builder = PromptBuilder(
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        skills_manager=skills_manager,
    )
    
    # Pass to AgentManager
    agent_manager = AgentManager(config, prompt_builder=prompt_builder)
    
    # ... existing session/routing setup
    
    # Update command handler factory
    def command_handler_factory(messages, agent_id="default"):
        return CommandHandler(
            store, guard, messages,
            router=router,
            memory_store=memory_store,
            prompt_builder=prompt_builder,
            skills_manager=skills_manager,
            current_agent_id=agent_id,
        )
    
    # ... rest of existing startup
```

#### Modified Router

The Router needs to pass `channel` and `agent_id` to the command handler and agent loop:

```python
# picoclaw/routing/router.py
class Router:
    def route(self, inbound: InboundMessage) -> str:
        agent_id, _ = self._binding_table.resolve(...)
        agent_id = agent_id or "default"
        
        # ... session key and load
        
        # Pass agent_id to command handler
        commands = self._command_handler_factory(messages, agent_id=agent_id)
        result = commands.parse(inbound.text)
        if result.handled:
            return result.output or ""
        
        # Pass channel to agent loop
        agent = self._agent_manager.create_agent_loop(
            agent_id, 
            self._tools,
            channel=inbound.channel,  # Pass channel
        )
        # ... rest of routing
```

#### Modified AgentLoop

```python
# picoclaw/core/loop.py
class AgentLoop:
    def __init__(
        self,
        config: Config,
        provider: LLMProvider,
        prompt_builder: PromptBuilder | None = None,
        agent_id: str = "default",
        channel: str = "cli",
    ):
        self.prompt_builder = prompt_builder
        self.agent_id = agent_id
        self.channel = channel
        # ... existing init
    
    def run(self, user_input: str, ...) -> str:
        # Rebuild system prompt each turn (for auto-recall)
        if self.prompt_builder:
            system_prompt = self.prompt_builder.build(
                agent_id=self.agent_id,
                channel=self.channel,
                user_message=user_input,
            )
            # Update or insert system message
            if self.messages and self.messages[0].role == "system":
                self.messages[0] = Message(role="system", content=system_prompt)
            else:
                self.messages.insert(0, Message(role="system", content=system_prompt))
        
        # ... rest of existing run()
```

#### Modified AgentManager

```python
# picoclaw/agents/manager.py
class AgentManager:
    def __init__(
        self,
        global_config: Config,
        prompt_builder: PromptBuilder | None = None,
    ):
        self._prompt_builder = prompt_builder
        # ... existing init
    
    def create_agent_loop(
        self,
        agent_id: str,
        tools: list[Tool],
        channel: str = "cli",
    ) -> AgentLoop:
        # ... existing provider setup
        
        loop = AgentLoop(
            config=loop_config,
            provider=provider,
            prompt_builder=self._prompt_builder,
            agent_id=agent_id,
            channel=channel,
        )
        
        # ... register tools
        return loop
```

---

## Testing Strategy

### Unit Tests

```
tests/
├── test_bootstrap_loader.py
│   ├── test_load_global_files
│   ├── test_load_agent_overrides
│   ├── test_per_file_token_cap
│   └── test_total_token_cap
├── test_memory_store.py
│   ├── test_add_memory
│   ├── test_search_memories
│   ├── test_hierarchical_search
│   └── test_load_evergreen
├── test_tfidf_search.py
│   ├── test_tokenize
│   ├── test_compute_tfidf
│   ├── test_cosine_similarity
│   └── test_mmr_rerank
├── test_skills_manager.py
│   ├── test_discover_skills
│   ├── test_parse_skill
│   ├── test_agent_overrides
│   └── test_build_skills_block
└── test_prompt_builder.py
    ├── test_build_full_prompt
    ├── test_build_minimal_prompt
    ├── test_auto_recall
    └── test_8_layers
```

### Integration Tests

```
tests/
└── test_intelligence_integration.py
    ├── test_full_startup_with_intelligence
    ├── test_auto_recall_in_conversation
    ├── test_remember_command
    ├── test_recall_command
    └── test_prompt_rebuilds_each_turn
```

---

## Summary

| Component | Module | Purpose |
|-----------|--------|---------|
| BootstrapLoader | `bootstrap/loader.py` | Load IDENTITY.md, SOUL.md, etc. with caps |
| MemoryStore | `memory/store.py` | Store/search memories hierarchically |
| TFIDFSearch | `memory/search.py` | TF-IDF + MMR search algorithm |
| SkillsManager | `skills/discovery.py` | Discover and parse SKILL.md files |
| PromptBuilder | `core/prompt_builder.py` | 8-layer prompt assembly |
| Commands | `sessions/commands.py` | /remember, /recall, /skills, etc. |

**Key Behaviors:**
- System prompt rebuilt every turn (for auto-recall)
- Per-agent files override global files
- Hierarchical memory: global → agent → session
- TF-IDF search with time decay and MMR diversity
- Skills discovered from configurable directories
