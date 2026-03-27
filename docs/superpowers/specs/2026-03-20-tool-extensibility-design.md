# Tool Extensibility Design

**Date:** 2026-03-20  
**Status:** Approved  
**Author:** AI-assisted design session

## Overview

Extend PicoClaw's tool system to make adding new tools simple and support a full assistant toolkit. Replace verbose class-based tool definitions with a decorator-based approach that infers JSON schemas from type hints.

### Goals

- Decorator-based tool definitions with minimal boilerplate
- Auto-discovery of built-in tools
- User plugin support from configurable folder
- Initial toolkit: shell, file operations, web tools
- Backward compatibility with existing `Tool` ABC

### Non-Goals (for this iteration)

- Calendar/email integration
- Image generation tools
- Sandboxed execution
- Tool versioning

## Architecture

### File Structure

```
picoclaw/
├── tools/
│   ├── __init__.py          # Exports: tool, SafetyLevel, get_all_tools, discover_tools
│   ├── base.py              # Tool ABC, SafetyLevel enum, FunctionTool class
│   ├── decorator.py         # @tool decorator implementation
│   ├── registry.py          # Global registry, discovery logic
│   └── builtin/
│       ├── __init__.py      # Imports all builtin modules to trigger registration
│       ├── shell.py         # shell()
│       ├── files.py         # read_file(), write_file(), edit_file(), list_directory()
│       └── web.py           # web_search(), fetch_url()
```

## Core Components

### 1. The `@tool` Decorator (`decorator.py`)

Transforms a plain function into a Tool-compatible object.

**Usage:**

```python
from picoclaw.tools import tool, SafetyLevel

@tool(safety=SafetyLevel.SAFE)
def read_file(path: str, encoding: str = "utf-8") -> str:
    """Read a file and return its contents."""
    return Path(path).read_text(encoding=encoding)
```

**What the decorator does:**

1. Extracts `name` from function name
2. Extracts `description` from docstring first line
3. Generates `parameters` JSON schema from type hints using Pydantic
4. Wraps function in a `FunctionTool` object
5. Registers the tool in the global registry

**Implementation:**

```python
import inspect
from typing import Callable, get_type_hints
from pydantic import TypeAdapter

# Note: Import SafetyLevel and FunctionTool from base.py
# Registry import is deferred to avoid circular imports

_deferred_registrations: list = []

def tool(
    safety: "SafetyLevel" = None,
    name: str | None = None,
):
    """Decorator to create a tool from a function.
    
    Registration is deferred until discover_tools() is called to avoid
    circular import issues.
    """
    from .base import SafetyLevel, FunctionTool
    
    if safety is None:
        safety = SafetyLevel.MODERATE
    
    def decorator(fn: Callable) -> FunctionTool:
        tool_name = name or fn.__name__
        description = (fn.__doc__ or "").split("\n")[0].strip()
        
        # Get type hints and build schema
        hints = get_type_hints(fn)
        sig = inspect.signature(fn)
        
        properties = {}
        required = []
        
        for param_name, param in sig.parameters.items():
            if param_name == "return":
                continue
            
            param_type = hints.get(param_name, str)
            
            # Use Pydantic to generate JSON schema for the type
            try:
                schema = TypeAdapter(param_type).json_schema()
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
        
        # Defer registration to avoid circular imports
        _deferred_registrations.append(wrapped)
        return wrapped
    
    return decorator

def _flush_registrations():
    """Called by registry.discover_tools() to register all deferred tools."""
    from .registry import register
    for tool in _deferred_registrations:
        register(tool)
    _deferred_registrations.clear()
```

**Supported type hints:**

| Type | JSON Schema |
|------|-------------|
| `str` | `{"type": "string"}` |
| `int` | `{"type": "integer"}` |
| `float` | `{"type": "number"}` |
| `bool` | `{"type": "boolean"}` |
| `str \| None` | `{"type": "string"}` (nullable) |
| `Literal["a", "b"]` | `{"type": "string", "enum": ["a", "b"]}` |
| `list[str]` | `{"type": "array", "items": {"type": "string"}}` |

### 2. FunctionTool Class (`base.py`)

Wraps a decorated function to implement the Tool interface. Inherits from `Tool` ABC for type compatibility.

```python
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

### 3. Tool Registry (`registry.py`)

Global registry for tool discovery.

```python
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
    """Discover and load all tools.
    
    1. Load built-in tools from picoclaw/tools/builtin/
    2. Load user plugins from plugins_dir (if provided)
    
    Args:
        plugins_dir: Optional path to user plugins directory
        force: If True, re-discover even if already discovered
    """
    global _discovered
    if _discovered and not force:
        return
    
    # Flush deferred registrations from decorator
    from .decorator import _flush_registrations
    
    # 1. Import builtin tools (triggers decorator registrations)
    from picoclaw.tools import builtin  # noqa: F401
    
    # 2. Flush all deferred registrations
    _flush_registrations()
    
    # 3. Load user plugins
    if plugins_dir:
        plugins_path = Path(plugins_dir).expanduser()
        if plugins_path.exists():
            _load_plugins_from_dir(plugins_path)
            _flush_registrations()  # Flush any plugin registrations
    
    _discovered = True

def _load_plugins_from_dir(plugins_path: Path) -> None:
    """Load all .py files from a directory as plugins."""
    for file in plugins_path.glob("*.py"):
        if file.name.startswith("_"):
            continue
        _load_module_from_file(file)
    
    # Also load packages (directories with __init__.py)
    for dir in plugins_path.iterdir():
        if dir.is_dir() and (dir / "__init__.py").exists():
            _load_module_from_file(dir / "__init__.py")

def _load_module_from_file(file: Path) -> None:
    """Load a Python module from a file path.
    
    Errors are logged but don't crash the application.
    """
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

### 4. Built-in Tools

#### Shell (`builtin/shell.py`)

```python
import subprocess
from picoclaw.tools import tool, SafetyLevel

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

#### File Operations (`builtin/files.py`)

```python
from pathlib import Path
from picoclaw.tools import tool, SafetyLevel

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
    """Replace old_text with new_text in a file."""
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

#### Web Tools (`builtin/web.py`)

```python
import httpx
from picoclaw.tools import tool, SafetyLevel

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
    """Search the web for information. Returns a summary of results."""
    # Placeholder - would integrate with a search API
    return f"Web search not yet implemented. Query: {query}"
```

### 5. Updated `__init__.py`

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

### 6. CLI Integration

Update CLI to use auto-discovery:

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
    for tool in get_all_tools():
        agent.register_tool(tool)
    
    # ... rest of CLI
```

### 7. Config Updates

Add plugins directory to config:

```python
# picoclaw/core/config.py
@dataclass
class Config:
    # ... existing fields ...
    plugins_dir: str | None = None
    
    def _load_from_env(self) -> None:
        # ... existing code ...
        if plugins := os.getenv("PICOCLAW_PLUGINS_DIR"):
            self.plugins_dir = plugins
```

## Dependencies

Add to `pyproject.toml`:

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

## Backward Compatibility

- Existing `Tool` ABC remains unchanged
- `ShellTool` class still works (can be deprecated later)
- `agent.register_tool()` still works for manual registration
- New decorator-based tools coexist with class-based tools

## Migration Path

1. Add new decorator system alongside existing
2. Migrate `ShellTool` to `@tool` decorator
3. Remove old `ShellTool` class (optional, can keep for reference)
4. Document new approach as preferred

## Testing Strategy

- Unit test `@tool` decorator schema generation
- Unit test registry functions
- Unit test each built-in tool
- Integration test discovery from plugins directory
- Test backward compatibility with class-based tools

## Success Criteria

1. Can define a new tool in ~5 lines with `@tool` decorator
2. Built-in tools auto-discovered on startup
3. User plugins loaded from configured directory
4. All existing tests still pass
5. File and web tools work correctly
