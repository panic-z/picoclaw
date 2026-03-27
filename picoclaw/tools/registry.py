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
_BUILTIN_TOOLS: list["Tool"] = []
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


def _collect_builtin_tools() -> list["Tool"]:
    """Collect all builtin tools from the builtin modules."""
    from picoclaw.tools.builtin import shell as shell_mod
    from picoclaw.tools.builtin import files as files_mod
    from picoclaw.tools.builtin import web as web_mod
    from picoclaw.tools.builtin import scheduling as scheduling_mod
    from picoclaw.tools.builtin import workspace as workspace_mod
    from .base import FunctionTool

    tools = []
    for mod in [shell_mod, files_mod, web_mod, scheduling_mod, workspace_mod]:
        for name in dir(mod):
            obj = getattr(mod, name)
            if isinstance(obj, FunctionTool):
                tools.append(obj)
    return tools


def discover_tools(plugins_dir: str | None = None, force: bool = False) -> None:
    """Discover and load all tools."""
    global _discovered, _BUILTIN_TOOLS
    if _discovered and not force:
        return

    # Flush deferred registrations from decorator (for first-time imports)
    from .decorator import _flush_registrations

    # Import builtin tools (triggers decorator registrations on first import)
    from picoclaw.tools import builtin  # noqa: F401

    # Flush any deferred registrations
    _flush_registrations()

    # Collect and cache builtin tools if not already done
    if not _BUILTIN_TOOLS:
        _BUILTIN_TOOLS = _collect_builtin_tools()

    # Register all builtin tools (handles re-registration on force=True)
    for t in _BUILTIN_TOOLS:
        register(t)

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
