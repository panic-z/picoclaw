# OpenClaw Agent Loop Design

**Date:** 2026-03-20  
**Status:** Approved  
**Author:** AI-assisted design session

## Overview

PicoClaw (OpenClaw) is a Python-based personal assistant agent with a modular architecture. This spec covers the core agent loop — the foundation that orchestrates LLM calls, tool execution, and conversation management.

### Goals

- Simple, understandable agent loop
- Support multiple LLM providers (Anthropic, OpenAI)
- Minimal initial toolset (shell execution only)
- CLI interface, architected for future UI additions
- Configurable tool execution safety levels

### Non-Goals (for v1)

- Web UI
- Persistent memory/conversation history
- Advanced tools (file operations, web search, etc.)
- Multi-agent orchestration

## Architecture

### Project Structure

```
picoclaw/
├── pyproject.toml
├── README.md
├── picoclaw/
│   ├── __init__.py
│   ├── __main__.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── loop.py
│   │   ├── message.py
│   │   └── config.py
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── anthropic.py
│   │   └── openai.py
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   └── shell.py
│   └── cli/
│       ├── __init__.py
│       └── main.py
└── tests/
    ├── test_loop.py
    ├── test_providers.py
    └── test_tools.py
```

## Core Components

### 1. Agent Loop (`core/loop.py`)

The central orchestrator. Follows this cycle:

```
User Input → Build Messages → Call LLM → Parse Response → Execute Tools (if any) → Loop or Return
```

**AgentLoop class responsibilities:**
- Holds conversation history (list of messages)
- Manages the LLM provider instance
- Manages registered tools
- Runs until the LLM returns a final response (no tool calls)

**Initialization:**

```python
class AgentLoop:
    def __init__(self, config: Config):
        self.config = config
        self.provider = self._create_provider(config)
        self.tools: dict[str, Tool] = {}
        self.messages: list[Message] = []
        
        # Initialize with system prompt
        if config.system_prompt:
            self.messages.append(Message(role="system", content=config.system_prompt))
    
    def register_tool(self, tool: Tool) -> None:
        """Register a tool for the agent to use."""
        self.tools[tool.name] = tool
```

**Loop pseudocode:**

```python
def run(self, user_input: str, stream_callback: Callable[[str], None] | None = None) -> str:
    self.messages.append(Message(role="user", content=user_input))
    
    for _ in range(self.config.max_iterations):
        # Use streaming if callback provided, otherwise blocking
        if stream_callback:
            response = self._run_streaming(stream_callback)
        else:
            response = self.provider.chat(self.messages, list(self.tools.values()))
        
        self.messages.append(response)
        
        if not response.tool_calls:
            return response.content  # Final answer
        
        for tool_call in response.tool_calls:
            if self._requires_confirmation(tool_call):
                if not self._confirm_with_user(tool_call):
                    result = ToolResult(tool_call.id, "User declined", is_error=True)
                else:
                    result = self._execute_tool(tool_call)
            else:
                result = self._execute_tool(tool_call)
            
            self.messages.append(Message(
                role="tool",
                content=result.content,
                tool_call_id=result.tool_call_id
            ))
    
    raise MaxIterationsError("Agent loop exceeded max iterations")
```

**Tool confirmation UX:**

```python
def _confirm_with_user(self, tool_call: ToolCall) -> bool:
    """Prompt user to confirm tool execution. Returns True if approved."""
    # Display: "Run shell: ls -la /tmp? [y/N]"
    prompt = f"Run {tool_call.name}: {tool_call.arguments}? [y/N] "
    response = input(prompt).strip().lower()
    return response in ("y", "yes")
```

**Key behaviors:**
- Max iterations guard (default 20) prevents infinite loops
- Streaming support for real-time output
- Tool results (including errors) are fed back to the LLM

### 2. Message Types (`core/message.py`)

Provider-agnostic data structures for conversation history.

```python
from dataclasses import dataclass
from typing import Literal, Any

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]

@dataclass
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None

@dataclass
class ToolResult:
    tool_call_id: str
    content: str
    is_error: bool = False
```

### 3. LLM Provider Abstraction (`providers/base.py`)

Abstract interface for LLM providers.

```python
from abc import ABC, abstractmethod
from typing import Iterator
from ..core.message import Message
from ..tools.base import Tool

@dataclass
class StreamChunk:
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    is_final: bool = False

class LLMProvider(ABC):
    @abstractmethod
    def chat(self, messages: list[Message], tools: list[Tool]) -> Message:
        """Send messages, return assistant response."""
        pass
    
    @abstractmethod
    def chat_stream(self, messages: list[Message], tools: list[Tool]) -> Iterator[StreamChunk]:
        """Stream response chunks for real-time output."""
        pass
```

**Initial implementations:**
- `AnthropicProvider` — uses `anthropic` SDK
- `OpenAIProvider` — uses `openai` SDK

Providers handle format conversion internally. The loop never sees provider-specific types.

### 4. Tool System (`tools/base.py`)

```python
from abc import ABC, abstractmethod
from enum import Enum

class SafetyLevel(Enum):
    SAFE = "safe"           # Auto-execute
    MODERATE = "moderate"   # Confirm in normal mode
    DANGEROUS = "dangerous" # Always confirm

class Tool(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        pass
    
    @property
    @abstractmethod
    def description(self) -> str:
        pass
    
    @property
    @abstractmethod
    def parameters(self) -> dict:
        """JSON Schema for tool parameters."""
        pass
    
    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.MODERATE
    
    @abstractmethod
    def execute(self, **kwargs) -> str:
        pass
```

**Initial tool — ShellTool (`tools/shell.py`):**

```python
import subprocess
from .base import Tool, SafetyLevel

class ShellTool(Tool):
    def __init__(self, timeout: int = 60):
        self.timeout = timeout
    
    name = "shell"
    description = "Execute a shell command and return the output"
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to execute"
            }
        },
        "required": ["command"]
    }
    safety_level = SafetyLevel.DANGEROUS
    
    def execute(self, command: str) -> str:
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=self.timeout
            )
            output = result.stdout
            if result.stderr:
                output += f"\nSTDERR:\n{result.stderr}"
            if result.returncode != 0:
                output += f"\nExit code: {result.returncode}"
            return output
        except subprocess.TimeoutExpired:
            return f"Error: Command timed out after {self.timeout} seconds"
```

**Shell tool limitations:**
- Working directory does not persist between calls. Commands like `cd /tmp && ls` work within a single call, but subsequent calls start fresh from the process working directory.
- Timeout is configurable via `Config.shell_timeout` (default 60s).

### 5. Configuration (`core/config.py`)

```python
from dataclasses import dataclass, field
from pathlib import Path
import os

class SafetyMode(Enum):
    YOLO = "yolo"         # Auto-execute all tools
    NORMAL = "normal"     # Confirm dangerous, auto-execute safe
    PARANOID = "paranoid" # Confirm everything

@dataclass
class Config:
    # LLM settings
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    
    # System prompt
    system_prompt: str = "You are a helpful assistant with access to shell commands. Use tools when needed to help the user."
    
    # Safety settings
    safety_mode: SafetyMode = SafetyMode.NORMAL
    
    # Loop settings
    max_iterations: int = 20
    shell_timeout: int = 60  # seconds
    
    # API keys
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    
    @classmethod
    def load(cls) -> "Config":
        """Load config from file, env vars, with defaults."""
        config = cls()
        
        # Load from config file if exists
        config_paths = [
            Path.cwd() / "picoclaw.toml",
            Path.home() / ".picoclaw" / "config.toml",
        ]
        for path in config_paths:
            if path.exists():
                config._load_from_file(path)
                break
        
        # Override with env vars
        config._load_from_env()
        
        return config
    
    def _load_from_file(self, path: Path) -> None:
        import tomllib
        with open(path, "rb") as f:
            data = tomllib.load(f)
        for key, value in data.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    def _load_from_env(self) -> None:
        if key := os.getenv("ANTHROPIC_API_KEY"):
            self.anthropic_api_key = key
        if key := os.getenv("OPENAI_API_KEY"):
            self.openai_api_key = key
        if provider := os.getenv("PICOCLAW_PROVIDER"):
            self.provider = provider
        if model := os.getenv("PICOCLAW_MODEL"):
            self.model = model
        if safety := os.getenv("PICOCLAW_SAFETY_MODE"):
            self.safety_mode = safety
```

**Safety modes:**
- `yolo` — auto-execute all tools without confirmation
- `normal` — auto-execute SAFE tools, confirm MODERATE and DANGEROUS
- `paranoid` — confirm every tool execution

### 6. CLI Interface (`cli/main.py`)

Simple REPL with streaming output.

```python
from rich.console import Console
from rich.prompt import Prompt
from ..core.loop import AgentLoop
from ..core.config import Config

def main():
    console = Console()
    config = Config.load()
    
    # Validate config
    if config.provider == "anthropic" and not config.anthropic_api_key:
        console.print("[red]Error: ANTHROPIC_API_KEY not set[/red]")
        return 1
    
    agent = AgentLoop(config)
    
    console.print(f"[bold]OpenClaw v0.1.0[/bold] | {config.provider} ({config.model}) | Safety: {config.safety_mode}")
    console.print("Type 'exit' or Ctrl+C to quit.\n")
    
    while True:
        try:
            user_input = Prompt.ask("[bold cyan]You[/bold cyan]")
            if user_input.lower() in ("exit", "quit"):
                break
            
            console.print("[bold green]Assistant[/bold green]:", end=" ")
            response = agent.run(user_input, stream_callback=console.print)
            console.print()
            
        except KeyboardInterrupt:
            console.print("\n[dim]Interrupted[/dim]")
            break
    
    return 0
```

**CLI arguments (via argparse):**

```bash
picoclaw [options]

Options:
  --provider {anthropic,openai}  LLM provider
  --model MODEL                  Model name
  --safety-mode {yolo,normal,paranoid}  Tool execution safety
  -v, --verbose                  Verbose output
```

## Error Handling

| Scenario | Handling |
|----------|----------|
| API key missing | Clear error at startup, exit with code 1 |
| API rate limit / timeout | Retry with exponential backoff (max 3), then surface error. Retry logic lives in each provider implementation. |
| Malformed tool call from LLM | Log warning, skip that call, continue |
| Tool execution fails | Return error to LLM as ToolResult with `is_error=True` |
| Max iterations reached | Stop loop, inform user, return partial result |
| User Ctrl+C | Graceful shutdown |

## Dependencies

```toml
[project]
name = "picoclaw"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "anthropic>=0.30.0",
    "openai>=1.30.0",
    "rich>=13.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.23.0",
    "ruff>=0.3.0",
]

[project.scripts]
picoclaw = "picoclaw.cli.main:main"
```

## Future Extensions (out of scope for v1)

- **More tools:** file read/write, web search, HTTP requests
- **Conversation persistence:** save/load chat history
- **Custom system prompts:** user-configurable agent persona (v1 has a default)
- **Web UI:** browser-based interface
- **MCP support:** Model Context Protocol for tool discovery
- **Multi-agent:** sub-agent spawning and coordination
- **One-shot mode:** `picoclaw -c "command"` for scripting

## Testing Strategy

**Approach:** Unit test each component in isolation; mock LLM providers for loop tests.

- **`test_loop.py`:** Test the agent loop with a mock provider that returns scripted responses. Verify tool execution flow, max iterations, error handling.
- **`test_providers.py`:** Test format conversion (our Message types ↔ provider formats). Integration tests with real APIs are optional/manual.
- **`test_tools.py`:** Test tool execution directly. For ShellTool, test with safe commands like `echo`.

**Mock provider example:**

```python
class MockProvider(LLMProvider):
    def __init__(self, responses: list[Message]):
        self.responses = responses
        self.call_count = 0
    
    def chat(self, messages, tools):
        response = self.responses[self.call_count]
        self.call_count += 1
        return response
```

## Success Criteria

1. User can run `picoclaw` and have a conversation
2. Agent can execute shell commands when asked
3. Safety confirmation works according to configured mode
4. Works with both Anthropic and OpenAI providers
5. Streaming output provides responsive UX
