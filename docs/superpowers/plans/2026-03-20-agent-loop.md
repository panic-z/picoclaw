# Agent Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a working agent loop that can converse with users and execute shell commands via LLM tool calls.

**Architecture:** Modular Python package with separate layers for core loop logic, LLM providers, tools, and CLI. Provider-agnostic message types enable swapping LLM backends.

**Tech Stack:** Python 3.11+, anthropic SDK, openai SDK, rich (terminal UI)

---

## File Structure

```
picoclaw/
├── pyproject.toml              # Package config, dependencies
├── picoclaw/
│   ├── __init__.py             # Package version
│   ├── __main__.py             # Entry: python -m picoclaw
│   ├── core/
│   │   ├── __init__.py
│   │   ├── message.py          # Message, ToolCall, ToolResult dataclasses
│   │   ├── config.py           # Config, SafetyMode
│   │   └── loop.py             # AgentLoop class
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py             # LLMProvider ABC
│   │   ├── anthropic.py        # AnthropicProvider
│   │   └── openai.py           # OpenAIProvider
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── base.py             # Tool ABC, SafetyLevel
│   │   └── shell.py            # ShellTool
│   └── cli/
│       ├── __init__.py
│       └── main.py             # CLI entry point
└── tests/
    ├── __init__.py
    ├── test_message.py
    ├── test_config.py
    ├── test_tools.py
    ├── test_loop.py
    └── test_providers.py
```

---

## Task 1: Project Setup

**Files:**
- Create: `pyproject.toml`
- Create: `picoclaw/__init__.py`
- Create: `picoclaw/__main__.py`

- [ ] **Step 1: Create pyproject.toml**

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
    "ruff>=0.3.0",
]

[project.scripts]
picoclaw = "picoclaw.cli.main:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

- [ ] **Step 2: Create package init**

```python
# picoclaw/__init__.py
__version__ = "0.1.0"
```

- [ ] **Step 3: Create __main__.py**

```python
# picoclaw/__main__.py
from picoclaw.cli.main import main

if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Create virtual env and install**

Run: `cd /path/to/picoclaw && python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"`

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml picoclaw/
git commit -m "chore: initialize project structure"
```

---

## Task 2: Message Types

**Files:**
- Create: `picoclaw/core/__init__.py`
- Create: `picoclaw/core/message.py`
- Create: `tests/__init__.py`
- Create: `tests/test_message.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_message.py
from picoclaw.core.message import Message, ToolCall, ToolResult

def test_message_creation():
    msg = Message(role="user", content="hello")
    assert msg.role == "user"
    assert msg.content == "hello"
    assert msg.tool_calls is None

def test_tool_call_creation():
    tc = ToolCall(id="123", name="shell", arguments={"command": "ls"})
    assert tc.name == "shell"
    assert tc.arguments["command"] == "ls"

def test_tool_result_creation():
    tr = ToolResult(tool_call_id="123", content="output", is_error=False)
    assert tr.tool_call_id == "123"
    assert not tr.is_error
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_message.py -v`
Expected: FAIL (module not found)

- [ ] **Step 3: Implement message types**

```python
# picoclaw/core/__init__.py
from .message import Message, ToolCall, ToolResult

__all__ = ["Message", "ToolCall", "ToolResult"]
```

```python
# picoclaw/core/message.py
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

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_message.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/core/ tests/
git commit -m "feat: add message types"
```

---

## Task 3: Configuration

**Files:**
- Create: `picoclaw/core/config.py`
- Create: `tests/test_config.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_config.py
from picoclaw.core.config import Config, SafetyMode

def test_config_defaults():
    config = Config()
    assert config.provider == "anthropic"
    assert config.safety_mode == SafetyMode.NORMAL
    assert config.max_iterations == 20

def test_safety_mode_enum():
    assert SafetyMode.YOLO.value == "yolo"
    assert SafetyMode.NORMAL.value == "normal"
    assert SafetyMode.PARANOID.value == "paranoid"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_config.py -v`
Expected: FAIL

- [ ] **Step 3: Implement config**

```python
# picoclaw/core/config.py
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import os

class SafetyMode(Enum):
    YOLO = "yolo"
    NORMAL = "normal"
    PARANOID = "paranoid"

@dataclass
class Config:
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    system_prompt: str = "You are a helpful assistant with access to shell commands."
    safety_mode: SafetyMode = SafetyMode.NORMAL
    max_iterations: int = 20
    shell_timeout: int = 60
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None

    @classmethod
    def load(cls) -> "Config":
        config = cls()
        config._load_from_env()
        return config

    def _load_from_env(self) -> None:
        if key := os.getenv("ANTHROPIC_API_KEY"):
            self.anthropic_api_key = key
        if key := os.getenv("OPENAI_API_KEY"):
            self.openai_api_key = key
```

- [ ] **Step 4: Update core __init__.py**

```python
# picoclaw/core/__init__.py
from .message import Message, ToolCall, ToolResult
from .config import Config, SafetyMode

__all__ = ["Message", "ToolCall", "ToolResult", "Config", "SafetyMode"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_config.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/core/config.py tests/test_config.py
git commit -m "feat: add configuration system"
```

---

## Task 4: Tool Base Class

**Files:**
- Create: `picoclaw/tools/__init__.py`
- Create: `picoclaw/tools/base.py`
- Create: `tests/test_tools.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_tools.py
from picoclaw.tools.base import Tool, SafetyLevel

def test_safety_level_enum():
    assert SafetyLevel.SAFE.value == "safe"
    assert SafetyLevel.DANGEROUS.value == "dangerous"

def test_tool_interface():
    class DummyTool(Tool):
        @property
        def name(self) -> str:
            return "dummy"
        
        @property
        def description(self) -> str:
            return "A dummy tool"
        
        @property
        def parameters(self) -> dict:
            return {"type": "object", "properties": {}}
        
        def execute(self, **kwargs) -> str:
            return "done"
    
    tool = DummyTool()
    assert tool.name == "dummy"
    assert tool.safety_level == SafetyLevel.MODERATE
    assert tool.execute() == "done"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_tools.py -v`
Expected: FAIL

- [ ] **Step 3: Implement tool base**

```python
# picoclaw/tools/__init__.py
from .base import Tool, SafetyLevel

__all__ = ["Tool", "SafetyLevel"]
```

```python
# picoclaw/tools/base.py
from abc import ABC, abstractmethod
from enum import Enum

class SafetyLevel(Enum):
    SAFE = "safe"
    MODERATE = "moderate"
    DANGEROUS = "dangerous"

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
        pass

    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.MODERATE

    @abstractmethod
    def execute(self, **kwargs) -> str:
        pass
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/ tests/test_tools.py
git commit -m "feat: add tool base class"
```

---

## Task 5: Shell Tool

**Files:**
- Create: `picoclaw/tools/shell.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing test**

```python
# Add to tests/test_tools.py
from picoclaw.tools.shell import ShellTool

def test_shell_tool_properties():
    tool = ShellTool()
    assert tool.name == "shell"
    assert tool.safety_level == SafetyLevel.DANGEROUS
    assert "command" in tool.parameters["properties"]

def test_shell_tool_execute():
    tool = ShellTool(timeout=5)
    result = tool.execute(command="echo hello")
    assert "hello" in result

def test_shell_tool_timeout():
    tool = ShellTool(timeout=1)
    result = tool.execute(command="sleep 5")
    assert "timed out" in result.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_tools.py::test_shell_tool_properties -v`
Expected: FAIL

- [ ] **Step 3: Implement shell tool**

```python
# picoclaw/tools/shell.py
import subprocess
from .base import Tool, SafetyLevel

class ShellTool(Tool):
    def __init__(self, timeout: int = 60):
        self._timeout = timeout

    @property
    def name(self) -> str:
        return "shell"

    @property
    def description(self) -> str:
        return "Execute a shell command and return the output"

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command to execute"
                }
            },
            "required": ["command"]
        }

    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.DANGEROUS

    def execute(self, command: str) -> str:
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=self._timeout
            )
            output = result.stdout
            if result.stderr:
                output += f"\nSTDERR:\n{result.stderr}"
            if result.returncode != 0:
                output += f"\nExit code: {result.returncode}"
            return output or "(no output)"
        except subprocess.TimeoutExpired:
            return f"Error: Command timed out after {self._timeout} seconds"
```

- [ ] **Step 4: Update tools __init__.py**

```python
# picoclaw/tools/__init__.py
from .base import Tool, SafetyLevel
from .shell import ShellTool

__all__ = ["Tool", "SafetyLevel", "ShellTool"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_tools.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/tools/ tests/test_tools.py
git commit -m "feat: add shell tool"
```

---

## Task 6: LLM Provider Base

**Files:**
- Create: `picoclaw/providers/__init__.py`
- Create: `picoclaw/providers/base.py`

- [ ] **Step 1: Create provider base**

```python
# picoclaw/providers/__init__.py
from .base import LLMProvider

__all__ = ["LLMProvider"]
```

```python
# picoclaw/providers/base.py
from abc import ABC, abstractmethod
from typing import Iterator
from dataclasses import dataclass

from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool

@dataclass
class StreamChunk:
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    is_final: bool = False

class LLMProvider(ABC):
    @abstractmethod
    def chat(self, messages: list[Message], tools: list[Tool]) -> Message:
        pass

    @abstractmethod
    def chat_stream(self, messages: list[Message], tools: list[Tool]) -> Iterator[StreamChunk]:
        pass
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/providers/
git commit -m "feat: add LLM provider base class"
```

---

## Task 7: Anthropic Provider

**Files:**
- Create: `picoclaw/providers/anthropic.py`
- Modify: `picoclaw/providers/__init__.py`

- [ ] **Step 1: Implement Anthropic provider**

```python
# picoclaw/providers/anthropic.py
from typing import Iterator
import anthropic

from .base import LLMProvider, StreamChunk
from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool

class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514"):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def _convert_messages(self, messages: list[Message]) -> tuple[str | None, list[dict]]:
        system = None
        converted = []
        for msg in messages:
            if msg.role == "system":
                system = msg.content
            elif msg.role == "user":
                converted.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                content = []
                if msg.content:
                    content.append({"type": "text", "text": msg.content})
                if msg.tool_calls:
                    for tc in msg.tool_calls:
                        content.append({
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.arguments
                        })
                converted.append({"role": "assistant", "content": content})
            elif msg.role == "tool":
                converted.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": msg.tool_call_id,
                        "content": msg.content
                    }]
                })
        return system, converted

    def _convert_tools(self, tools: list[Tool]) -> list[dict]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters
            }
            for t in tools
        ]

    def chat(self, messages: list[Message], tools: list[Tool]) -> Message:
        system, converted = self._convert_messages(messages)
        kwargs = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": converted,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        response = self.client.messages.create(**kwargs)

        content = None
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                content = block.text
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=block.input
                ))

        return Message(
            role="assistant",
            content=content,
            tool_calls=tool_calls if tool_calls else None
        )

    def chat_stream(self, messages: list[Message], tools: list[Tool]) -> Iterator[StreamChunk]:
        system, converted = self._convert_messages(messages)
        kwargs = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": converted,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        with self.client.messages.stream(**kwargs) as stream:
            for text in stream.text_stream:
                yield StreamChunk(content=text)

        final = stream.get_final_message()
        tool_calls = []
        for block in final.content:
            if block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=block.input
                ))
        yield StreamChunk(tool_calls=tool_calls if tool_calls else None, is_final=True)
```

- [ ] **Step 2: Update providers __init__.py**

```python
# picoclaw/providers/__init__.py
from .base import LLMProvider, StreamChunk
from .anthropic import AnthropicProvider

__all__ = ["LLMProvider", "StreamChunk", "AnthropicProvider"]
```

- [ ] **Step 3: Commit**

```bash
git add picoclaw/providers/
git commit -m "feat: add Anthropic provider"
```

---

## Task 8: Agent Loop

**Files:**
- Create: `picoclaw/core/loop.py`
- Modify: `picoclaw/core/__init__.py`
- Create: `tests/test_loop.py`

- [ ] **Step 1: Write failing test with mock provider**

```python
# tests/test_loop.py
from picoclaw.core.loop import AgentLoop, MaxIterationsError
from picoclaw.core import Config, SafetyMode, Message, ToolCall
from picoclaw.providers.base import LLMProvider, StreamChunk
from picoclaw.tools import ShellTool

class MockProvider(LLMProvider):
    def __init__(self, responses: list[Message]):
        self.responses = responses
        self.call_count = 0

    def chat(self, messages, tools):
        resp = self.responses[self.call_count]
        self.call_count += 1
        return resp

    def chat_stream(self, messages, tools):
        yield StreamChunk(is_final=True)

def test_simple_conversation():
    provider = MockProvider([
        Message(role="assistant", content="Hello!")
    ])
    config = Config()
    loop = AgentLoop(config, provider)
    result = loop.run("Hi")
    assert result == "Hello!"

def test_tool_execution():
    from picoclaw.core import SafetyMode
    provider = MockProvider([
        Message(role="assistant", content=None, tool_calls=[
            ToolCall(id="1", name="shell", arguments={"command": "echo test"})
        ]),
        Message(role="assistant", content="Done!")
    ])
    config = Config(safety_mode=SafetyMode.YOLO)
    loop = AgentLoop(config, provider)
    loop.register_tool(ShellTool())
    result = loop.run("Run echo")
    assert result == "Done!"
    assert provider.call_count == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_loop.py -v`
Expected: FAIL

- [ ] **Step 3: Implement agent loop**

```python
# picoclaw/core/loop.py
from typing import Callable

from picoclaw.core.config import Config, SafetyMode
from picoclaw.core.message import Message, ToolCall, ToolResult
from picoclaw.providers.base import LLMProvider
from picoclaw.tools.base import Tool, SafetyLevel

class MaxIterationsError(Exception):
    pass

class AgentLoop:
    def __init__(self, config: Config, provider: LLMProvider):
        self.config = config
        self.provider = provider
        self.tools: dict[str, Tool] = {}
        self.messages: list[Message] = []
        if config.system_prompt:
            self.messages.append(Message(role="system", content=config.system_prompt))

    def register_tool(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def run(self, user_input: str, confirm_callback: Callable[[ToolCall], bool] | None = None) -> str:
        self.messages.append(Message(role="user", content=user_input))

        for _ in range(self.config.max_iterations):
            response = self.provider.chat(self.messages, list(self.tools.values()))
            self.messages.append(response)

            if not response.tool_calls:
                return response.content or ""

            for tc in response.tool_calls:
                if self._requires_confirmation(tc):
                    if confirm_callback and not confirm_callback(tc):
                        result = ToolResult(tc.id, "User declined", is_error=True)
                    else:
                        result = self._execute_tool(tc)
                else:
                    result = self._execute_tool(tc)

                self.messages.append(Message(
                    role="tool",
                    content=result.content,
                    tool_call_id=result.tool_call_id
                ))

        raise MaxIterationsError("Max iterations reached")

    def _requires_confirmation(self, tc: ToolCall) -> bool:
        tool = self.tools.get(tc.name)
        if not tool:
            return True
        if self.config.safety_mode == SafetyMode.YOLO:
            return False
        if self.config.safety_mode == SafetyMode.PARANOID:
            return True
        return tool.safety_level != SafetyLevel.SAFE

    def _execute_tool(self, tc: ToolCall) -> ToolResult:
        tool = self.tools.get(tc.name)
        if not tool:
            return ToolResult(tc.id, f"Unknown tool: {tc.name}", is_error=True)
        try:
            result = tool.execute(**tc.arguments)
            return ToolResult(tc.id, result)
        except Exception as e:
            return ToolResult(tc.id, f"Error: {e}", is_error=True)
```

- [ ] **Step 4: Update core __init__.py**

```python
# picoclaw/core/__init__.py
from .message import Message, ToolCall, ToolResult
from .config import Config, SafetyMode
from .loop import AgentLoop, MaxIterationsError

__all__ = ["Message", "ToolCall", "ToolResult", "Config", "SafetyMode", "AgentLoop", "MaxIterationsError"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_loop.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/core/loop.py tests/test_loop.py
git commit -m "feat: add agent loop"
```

---

## Task 9: OpenAI Provider

**Files:**
- Create: `picoclaw/providers/openai.py`
- Modify: `picoclaw/providers/__init__.py`
- Create: `tests/test_providers.py`

- [ ] **Step 1: Write test for provider format conversion**

```python
# tests/test_providers.py
from picoclaw.core.message import Message, ToolCall

def test_message_conversion_structure():
    """Test that our Message types can represent all needed data."""
    # System message
    sys_msg = Message(role="system", content="You are helpful")
    assert sys_msg.role == "system"
    
    # User message
    user_msg = Message(role="user", content="Hello")
    assert user_msg.role == "user"
    
    # Assistant with tool call
    asst_msg = Message(
        role="assistant",
        content=None,
        tool_calls=[ToolCall(id="1", name="shell", arguments={"command": "ls"})]
    )
    assert asst_msg.tool_calls[0].name == "shell"
    
    # Tool result
    tool_msg = Message(role="tool", content="file.txt", tool_call_id="1")
    assert tool_msg.tool_call_id == "1"
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_providers.py -v`
Expected: PASS

- [ ] **Step 3: Implement OpenAI provider**

```python
# picoclaw/providers/openai.py
from typing import Iterator
import openai

from .base import LLMProvider, StreamChunk
from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool

class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "gpt-4o"):
        self.client = openai.OpenAI(api_key=api_key)
        self.model = model

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        converted = []
        for msg in messages:
            if msg.role == "system":
                converted.append({"role": "system", "content": msg.content})
            elif msg.role == "user":
                converted.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                entry = {"role": "assistant"}
                if msg.content:
                    entry["content"] = msg.content
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": str(tc.arguments)
                            }
                        }
                        for tc in msg.tool_calls
                    ]
                converted.append(entry)
            elif msg.role == "tool":
                converted.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.content
                })
        return converted

    def _convert_tools(self, tools: list[Tool]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters
                }
            }
            for t in tools
        ]

    def chat(self, messages: list[Message], tools: list[Tool]) -> Message:
        converted = self._convert_messages(messages)
        kwargs = {
            "model": self.model,
            "messages": converted,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        response = self.client.chat.completions.create(**kwargs)
        choice = response.choices[0].message

        tool_calls = None
        if choice.tool_calls:
            import json
            tool_calls = [
                ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments)
                )
                for tc in choice.tool_calls
            ]

        return Message(
            role="assistant",
            content=choice.content,
            tool_calls=tool_calls
        )

    def chat_stream(self, messages: list[Message], tools: list[Tool]) -> Iterator[StreamChunk]:
        converted = self._convert_messages(messages)
        kwargs = {
            "model": self.model,
            "messages": converted,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        stream = self.client.chat.completions.create(**kwargs)
        for chunk in stream:
            if chunk.choices[0].delta.content:
                yield StreamChunk(content=chunk.choices[0].delta.content)
        yield StreamChunk(is_final=True)
```

- [ ] **Step 4: Update providers __init__.py**

```python
# picoclaw/providers/__init__.py
from .base import LLMProvider, StreamChunk
from .anthropic import AnthropicProvider
from .openai import OpenAIProvider

__all__ = ["LLMProvider", "StreamChunk", "AnthropicProvider", "OpenAIProvider"]
```

- [ ] **Step 5: Commit**

```bash
git add picoclaw/providers/ tests/test_providers.py
git commit -m "feat: add OpenAI provider"
```

---

## Task 10: CLI

**Files:**
- Create: `picoclaw/cli/__init__.py`
- Create: `picoclaw/cli/main.py`

- [ ] **Step 1: Create CLI package**

```python
# picoclaw/cli/__init__.py
from .main import main

__all__ = ["main"]
```

- [ ] **Step 2: Implement CLI**

```python
# picoclaw/cli/main.py
import sys
from rich.console import Console
from rich.prompt import Prompt

from picoclaw.core import Config, SafetyMode, AgentLoop
from picoclaw.providers.anthropic import AnthropicProvider
from picoclaw.providers.openai import OpenAIProvider
from picoclaw.tools import ShellTool

def create_provider(config: Config):
    if config.provider == "anthropic":
        if not config.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY not set")
        return AnthropicProvider(config.anthropic_api_key, config.model)
    elif config.provider == "openai":
        if not config.openai_api_key:
            raise ValueError("OPENAI_API_KEY not set")
        return OpenAIProvider(config.openai_api_key, config.model)
    else:
        raise ValueError(f"Unknown provider: {config.provider}")

def main() -> int:
    console = Console()
    config = Config.load()

    try:
        provider = create_provider(config)
    except ValueError as e:
        console.print(f"[red]Error: {e}[/red]")
        return 1

    agent = AgentLoop(config, provider)
    agent.register_tool(ShellTool(timeout=config.shell_timeout))

    console.print(f"[bold]PicoClaw v0.1.0[/bold] | {config.provider} ({config.model})")
    console.print("Type 'exit' to quit.\n")

    def confirm(tc):
        resp = Prompt.ask(f"Run [bold]{tc.name}[/bold]: {tc.arguments}? [y/N]")
        return resp.lower() in ("y", "yes")

    while True:
        try:
            user_input = Prompt.ask("[cyan]You[/cyan]")
            if user_input.lower() in ("exit", "quit"):
                break
            response = agent.run(user_input, confirm_callback=confirm)
            console.print(f"[green]Assistant[/green]: {response}\n")
        except KeyboardInterrupt:
            console.print("\n[dim]Bye![/dim]")
            break

    return 0

if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Test manually**

Run: `cd /path/to/picoclaw && source .venv/bin/activate && python -m picoclaw`
Expected: CLI starts, shows prompt

- [ ] **Step 3: Commit**

```bash
git add picoclaw/cli/
git commit -m "feat: add CLI interface"
```

---

## Task 11: Final Integration Test

- [ ] **Step 1: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Manual smoke test**

Run: `picoclaw` and try:
- "What is 2+2?" (no tool)
- "List files in current directory" (shell tool)

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat: complete agent loop v0.1.0"
```
