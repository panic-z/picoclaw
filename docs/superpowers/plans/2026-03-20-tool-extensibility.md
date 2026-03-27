# Tool Extensibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend PicoClaw's tool system with decorator-based definitions, auto-discovery, and built-in file/web tools.

**Architecture:** Add `@tool` decorator that infers JSON schemas from type hints, global registry with auto-discovery, and migrate existing shell tool to new pattern.

**Tech Stack:** Python 3.11+, Pydantic (schema generation), httpx (web tools)

---

## File Structure

```
picoclaw/tools/
├── __init__.py          # Updated exports
├── base.py              # Add FunctionTool class
├── decorator.py         # NEW: @tool decorator
├── registry.py          # NEW: Global registry, discovery
├── builtin/
│   ├── __init__.py      # NEW: Import all builtins
│   ├── shell.py         # NEW: Migrated shell tool
│   ├── files.py         # NEW: File operations
│   └── web.py           # NEW: Web tools
tests/
├── test_decorator.py    # NEW: Decorator tests
├── test_registry.py     # NEW: Registry tests
├── test_builtin_tools.py # NEW: Built-in tool tests
```

---

## Task 1: Add Dependencies

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add pydantic and httpx**

```toml
dependencies = [
    "anthropic>=0.30.0",
    "openai>=1.30.0",
    "rich>=13.0.0",
    "python-dotenv>=1.0.0",
    "pydantic>=2.0.0",
    "httpx>=0.27.0",
]
```

- [ ] **Step 2: Install dependencies**

Run: `cd /path/to/picoclaw && source .venv/bin/activate && pip install -e ".[dev]"`

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "chore: add pydantic and httpx dependencies"
```

---

## Task 2: FunctionTool Class

**Files:**
- Modify: `picoclaw/tools/base.py`
- Create: `tests/test_decorator.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_decorator.py
from picoclaw.tools.base import Tool, SafetyLevel, FunctionTool

def test_function_tool_is_tool():
    """FunctionTool should inherit from Tool."""
    ft = FunctionTool(
        fn=lambda: "test",
        name="test_tool",
        description="A test tool",
        parameters={"type": "object", "properties": {}},
        safety_level=SafetyLevel.SAFE,
    )
    assert isinstance(ft, Tool)
    assert ft.name == "test_tool"
    assert ft.description == "A test tool"
    assert ft.safety_level == SafetyLevel.SAFE

def test_function_tool_execute():
    """FunctionTool.execute should call the wrapped function."""
    def my_fn(x: str) -> str:
        return f"got {x}"
    
    ft = FunctionTool(
        fn=my_fn,
        name="my_fn",
        description="Test",
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        safety_level=SafetyLevel.MODERATE,
    )
    result = ft.execute(x="hello")
    assert result == "got hello"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_decorator.py -v`
Expected: FAIL (FunctionTool not found)

- [ ] **Step 3: Implement FunctionTool**

```python
# Add to picoclaw/tools/base.py
from typing import Callable

class FunctionTool(Tool):
    """A tool created from a decorated function."""
    
    def __init__(
        self,
        fn: Callable[..., str],
        name: str,
        description: str,
        parameters: dict,
        safety_level: SafetyLevel,
    ):
        self._fn = fn
        self._name = name
        self._description = description
        self._parameters = parameters
        self._safety_level = safety_level
    
    @property
    def name(self) -> str:
        return self._name
    
    @property
    def description(self) -> str:
        return self._description
    
    @property
    def parameters(self) -> dict:
        return self._parameters
    
    @property
    def safety_level(self) -> SafetyLevel:
        return self._safety_level
    
    def execute(self, **kwargs) -> str:
        result = self._fn(**kwargs)
        return str(result) if result is not None else ""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_decorator.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/base.py tests/test_decorator.py
git commit -m "feat: add FunctionTool class"
```

---

## Task 3: Tool Registry

**Files:**
- Create: `picoclaw/tools/registry.py`
- Create: `tests/test_registry.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_registry.py
from picoclaw.tools.registry import register, get_tool, get_all_tools, _TOOL_REGISTRY
from picoclaw.tools.base import FunctionTool, SafetyLevel

def test_register_and_get_tool():
    # Clear registry for test isolation
    _TOOL_REGISTRY.clear()
    
    ft = FunctionTool(
        fn=lambda: "test",
        name="test_tool",
        description="Test",
        parameters={},
        safety_level=SafetyLevel.SAFE,
    )
    register(ft)
    
    assert get_tool("test_tool") is ft
    assert get_tool("nonexistent") is None

def test_get_all_tools():
    _TOOL_REGISTRY.clear()
    
    ft1 = FunctionTool(fn=lambda: "", name="tool1", description="", parameters={}, safety_level=SafetyLevel.SAFE)
    ft2 = FunctionTool(fn=lambda: "", name="tool2", description="", parameters={}, safety_level=SafetyLevel.SAFE)
    
    register(ft1)
    register(ft2)
    
    tools = get_all_tools()
    assert len(tools) == 2
    assert ft1 in tools
    assert ft2 in tools
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_registry.py -v`
Expected: FAIL

- [ ] **Step 3: Implement registry**

```python
# picoclaw/tools/registry.py
from pathlib import Path
import importlib
import importlib.util
import logging
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import Tool

logger = logging.getLogger(__name__)

_TOOL_REGISTRY: dict[str, "Tool"] = {}
_discovered = False

def register(tool: "Tool") -> None:
    """Register a tool in the global registry."""
    _TOOL_REGISTRY[tool.name] = tool

def get_tool(name: str) -> "Tool | None":
    """Get a tool by name."""
    return _TOOL_REGISTRY.get(name)

def get_all_tools() -> list["Tool"]:
    """Get all registered tools."""
    return list(_TOOL_REGISTRY.values())

def discover_tools(plugins_dir: str | None = None, force: bool = False) -> None:
    """Discover and load all tools."""
    global _discovered
    if _discovered and not force:
        return
    
    # Flush deferred registrations from decorator
    from .decorator import _flush_registrations
    
    # Import builtin tools (triggers decorator registrations)
    from picoclaw.tools import builtin  # noqa: F401
    
    # Flush all deferred registrations
    _flush_registrations()
    
    # Load user plugins
    if plugins_dir:
        plugins_path = Path(plugins_dir).expanduser()
        if plugins_path.exists():
            _load_plugins_from_dir(plugins_path)
            _flush_registrations()
    
    _discovered = True

def _load_plugins_from_dir(plugins_path: Path) -> None:
    """Load all .py files from a directory as plugins."""
    for file in plugins_path.glob("*.py"):
        if file.name.startswith("_"):
            continue
        _load_module_from_file(file)
    
    for dir in plugins_path.iterdir():
        if dir.is_dir() and (dir / "__init__.py").exists():
            _load_module_from_file(dir / "__init__.py")

def _load_module_from_file(file: Path) -> None:
    """Load a Python module from a file path."""
    module_name = f"picoclaw_plugin_{file.stem}"
    try:
        spec = importlib.util.spec_from_file_location(module_name, file)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
    except Exception as e:
        logger.warning(f"Failed to load plugin {file}: {e}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_registry.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/registry.py tests/test_registry.py
git commit -m "feat: add tool registry"
```

---

## Task 4: @tool Decorator

**Files:**
- Create: `picoclaw/tools/decorator.py`
- Modify: `tests/test_decorator.py`

- [ ] **Step 1: Add failing test**

```python
# Add to tests/test_decorator.py
from picoclaw.tools.decorator import tool, _deferred_registrations

def test_tool_decorator_creates_function_tool():
    _deferred_registrations.clear()
    
    @tool(safety=SafetyLevel.SAFE)
    def my_tool(name: str) -> str:
        """Say hello to someone."""
        return f"Hello, {name}!"
    
    assert isinstance(my_tool, FunctionTool)
    assert my_tool.name == "my_tool"
    assert my_tool.description == "Say hello to someone."
    assert my_tool.safety_level == SafetyLevel.SAFE
    assert "name" in my_tool.parameters["properties"]

def test_tool_decorator_infers_schema():
    _deferred_registrations.clear()
    
    @tool()
    def typed_tool(count: int, flag: bool = False) -> str:
        """A tool with typed params."""
        return str(count)
    
    props = typed_tool.parameters["properties"]
    assert props["count"]["type"] == "integer"
    assert props["flag"]["type"] == "boolean"
    assert "count" in typed_tool.parameters["required"]
    assert "flag" not in typed_tool.parameters["required"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_decorator.py::test_tool_decorator_creates_function_tool -v`
Expected: FAIL

- [ ] **Step 3: Implement decorator**

```python
# picoclaw/tools/decorator.py
import inspect
from typing import Callable, get_type_hints
from pydantic import TypeAdapter

_deferred_registrations: list = []

def tool(
    safety: "SafetyLevel" = None,
    name: str | None = None,
):
    """Decorator to create a tool from a function."""
    from .base import SafetyLevel, FunctionTool
    
    if safety is None:
        safety = SafetyLevel.MODERATE
    
    def decorator(fn: Callable) -> FunctionTool:
        tool_name = name or fn.__name__
        description = (fn.__doc__ or "").split("\n")[0].strip()
        
        hints = get_type_hints(fn)
        sig = inspect.signature(fn)
        
        properties = {}
        required = []
        
        for param_name, param in sig.parameters.items():
            if param_name == "return":
                continue
            
            param_type = hints.get(param_name, str)
            
            try:
                schema = TypeAdapter(param_type).json_schema()
                # Remove pydantic metadata
                schema.pop("title", None)
            except Exception:
                schema = {"type": "string"}
            
            properties[param_name] = schema
            
            if param.default == inspect.Parameter.empty:
                required.append(param_name)
        
        parameters = {
            "type": "object",
            "properties": properties,
            "required": required,
        }
        
        wrapped = FunctionTool(
            fn=fn,
            name=tool_name,
            description=description,
            parameters=parameters,
            safety_level=safety,
        )
        
        _deferred_registrations.append(wrapped)
        return wrapped
    
    return decorator

def _flush_registrations():
    """Register all deferred tools."""
    from .registry import register
    for t in _deferred_registrations:
        register(t)
    _deferred_registrations.clear()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_decorator.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/decorator.py tests/test_decorator.py
git commit -m "feat: add @tool decorator"
```

---

## Task 5: Built-in Shell Tool

**Files:**
- Create: `picoclaw/tools/builtin/__init__.py`
- Create: `picoclaw/tools/builtin/shell.py`
- Create: `tests/test_builtin_tools.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_builtin_tools.py
from picoclaw.tools.builtin.shell import shell
from picoclaw.tools.base import FunctionTool, SafetyLevel

def test_shell_tool_exists():
    assert isinstance(shell, FunctionTool)
    assert shell.name == "shell"
    assert shell.safety_level == SafetyLevel.DANGEROUS

def test_shell_tool_execute():
    result = shell.execute(command="echo hello")
    assert "hello" in result
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_builtin_tools.py::test_shell_tool_exists -v`
Expected: FAIL

- [ ] **Step 3: Create builtin package**

```python
# picoclaw/tools/builtin/__init__.py
from . import shell
from . import files
from . import web

__all__ = ["shell", "files", "web"]
```

- [ ] **Step 4: Implement shell tool**

```python
# picoclaw/tools/builtin/shell.py
import subprocess
from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel

@tool(safety=SafetyLevel.DANGEROUS)
def shell(command: str, timeout: int = 60) -> str:
    """Execute a shell command and return the output."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        if result.returncode != 0:
            output += f"\nExit code: {result.returncode}"
        return output or "(no output)"
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout} seconds"
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_builtin_tools.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/tools/builtin/
git commit -m "feat: add built-in shell tool"
```

---

## Task 6: Built-in File Tools

**Files:**
- Create: `picoclaw/tools/builtin/files.py`
- Modify: `tests/test_builtin_tools.py`

- [ ] **Step 1: Add failing tests**

```python
# Add to tests/test_builtin_tools.py
import tempfile
import os
from picoclaw.tools.builtin.files import read_file, write_file, list_directory

def test_read_file():
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
        f.write("test content")
        f.flush()
        result = read_file.execute(path=f.name)
        assert result == "test content"
    os.unlink(f.name)

def test_write_file():
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
        path = f.name
    result = write_file.execute(path=path, content="new content")
    assert "Successfully" in result
    with open(path) as f:
        assert f.read() == "new content"
    os.unlink(path)

def test_list_directory():
    result = list_directory.execute(path=".")
    assert "[FILE]" in result or "[DIR]" in result
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_builtin_tools.py::test_read_file -v`
Expected: FAIL

- [ ] **Step 3: Implement file tools**

```python
# picoclaw/tools/builtin/files.py
from pathlib import Path
from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel

@tool(safety=SafetyLevel.SAFE)
def read_file(path: str, encoding: str = "utf-8") -> str:
    """Read a file and return its contents."""
    try:
        return Path(path).read_text(encoding=encoding)
    except FileNotFoundError:
        return f"Error: File not found: {path}"
    except Exception as e:
        return f"Error reading file: {e}"

@tool(safety=SafetyLevel.DANGEROUS)
def write_file(path: str, content: str) -> str:
    """Write content to a file. Creates or overwrites the file."""
    try:
        Path(path).write_text(content)
        return f"Successfully wrote {len(content)} characters to {path}"
    except Exception as e:
        return f"Error writing file: {e}"

@tool(safety=SafetyLevel.DANGEROUS)
def edit_file(path: str, old_text: str, new_text: str) -> str:
    """Replace old_text with new_text in a file (first occurrence only)."""
    try:
        file_path = Path(path)
        content = file_path.read_text()
        if old_text not in content:
            return f"Error: old_text not found in {path}"
        new_content = content.replace(old_text, new_text, 1)
        file_path.write_text(new_content)
        return f"Successfully edited {path}"
    except FileNotFoundError:
        return f"Error: File not found: {path}"
    except Exception as e:
        return f"Error editing file: {e}"

@tool(safety=SafetyLevel.SAFE)
def list_directory(path: str = ".") -> str:
    """List files and directories at the given path."""
    try:
        dir_path = Path(path)
        if not dir_path.exists():
            return f"Error: Path not found: {path}"
        if not dir_path.is_dir():
            return f"Error: Not a directory: {path}"
        
        items = []
        for item in sorted(dir_path.iterdir()):
            prefix = "[DIR] " if item.is_dir() else "[FILE]"
            items.append(f"{prefix} {item.name}")
        
        return "\n".join(items) if items else "(empty directory)"
    except Exception as e:
        return f"Error listing directory: {e}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_builtin_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/tools/builtin/files.py tests/test_builtin_tools.py
git commit -m "feat: add built-in file tools"
```

---

## Task 7: Built-in Web Tools

**Files:**
- Create: `picoclaw/tools/builtin/web.py`
- Modify: `tests/test_builtin_tools.py`

- [ ] **Step 1: Add test**

```python
# Add to tests/test_builtin_tools.py
from picoclaw.tools.builtin.web import fetch_url

def test_fetch_url_exists():
    from picoclaw.tools.base import FunctionTool, SafetyLevel
    assert isinstance(fetch_url, FunctionTool)
    assert fetch_url.safety_level == SafetyLevel.SAFE
```

- [ ] **Step 2: Implement web tools**

```python
# picoclaw/tools/builtin/web.py
import httpx
from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel

@tool(safety=SafetyLevel.SAFE)
def fetch_url(url: str) -> str:
    """Fetch content from a URL and return it as text."""
    try:
        with httpx.Client(timeout=30) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text[:10000]  # Limit response size
    except httpx.HTTPError as e:
        return f"Error fetching URL: {e}"
    except Exception as e:
        return f"Error: {e}"

@tool(safety=SafetyLevel.MODERATE)
def web_search(query: str) -> str:
    """Search the web for information. (Placeholder - not yet implemented)"""
    return f"Web search not yet implemented. Query: {query}"
```

- [ ] **Step 3: Run test**

Run: `pytest tests/test_builtin_tools.py -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add picoclaw/tools/builtin/web.py tests/test_builtin_tools.py
git commit -m "feat: add built-in web tools"
```

---

## Task 8: Update Tools __init__.py

**Files:**
- Modify: `picoclaw/tools/__init__.py`

- [ ] **Step 1: Update exports**

```python
# picoclaw/tools/__init__.py
from .base import Tool, SafetyLevel, FunctionTool
from .decorator import tool
from .registry import register, get_tool, get_all_tools, discover_tools

__all__ = [
    "Tool",
    "SafetyLevel",
    "FunctionTool",
    "tool",
    "register",
    "get_tool",
    "get_all_tools",
    "discover_tools",
]
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/tools/__init__.py
git commit -m "feat: update tools exports"
```

---

## Task 9: Update Config for Plugins

**Files:**
- Modify: `picoclaw/core/config.py`

- [ ] **Step 1: Add plugins_dir to Config**

```python
# Add to Config dataclass
plugins_dir: str | None = None

# Add to _load_from_env
if plugins := os.getenv("PICOCLAW_PLUGINS_DIR"):
    self.plugins_dir = plugins
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/core/config.py
git commit -m "feat: add plugins_dir config"
```

---

## Task 10: Update CLI to Use Discovery

**Files:**
- Modify: `picoclaw/cli/main.py`

- [ ] **Step 1: Update CLI**

```python
# picoclaw/cli/main.py
from picoclaw.tools import discover_tools, get_all_tools

def main() -> int:
    console = Console()
    config = Config.load()
    
    # Discover all tools (built-in + plugins)
    discover_tools(plugins_dir=config.plugins_dir)
    
    try:
        provider = create_provider(config)
    except ValueError as e:
        console.print(f"[red]Error: {e}[/red]")
        return 1
    
    agent = AgentLoop(config, provider)
    
    # Register all discovered tools
    for t in get_all_tools():
        agent.register_tool(t)
    
    # ... rest unchanged
```

- [ ] **Step 2: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 3: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat: use tool discovery in CLI"
```

---

## Task 11: Remove Old ShellTool Class

**Files:**
- Delete: `picoclaw/tools/shell.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Update test imports**

Update `tests/test_tools.py` to import from builtin:
```python
from picoclaw.tools.builtin.shell import shell as ShellTool
```

Or remove shell-specific tests since they're now in `test_builtin_tools.py`.

- [ ] **Step 2: Delete old shell.py**

Run: `rm picoclaw/tools/shell.py`

- [ ] **Step 3: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "refactor: remove old ShellTool class"
```

---

## Task 12: Final Integration Test

- [ ] **Step 1: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Manual smoke test**

Run: `python -m picoclaw` and try:
- "Read the contents of pyproject.toml"
- "List files in the current directory"
- "What is 2+2?" (no tool)

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat: complete tool extensibility v0.2.0"
```
