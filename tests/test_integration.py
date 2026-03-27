# tests/test_integration.py
"""Integration tests for the tool extensibility system."""
import tempfile
import os
from pathlib import Path

from picoclaw.tools import (
    Tool,
    SafetyLevel,
    FunctionTool,
    tool,
    register,
    get_tool,
    get_all_tools,
    discover_tools,
)
from picoclaw.tools.registry import _TOOL_REGISTRY
from picoclaw.tools.decorator import _deferred_registrations


def test_full_tool_discovery_flow():
    """Test the complete tool discovery and registration flow."""
    # Clear registry and deferred registrations from other tests
    _TOOL_REGISTRY.clear()
    _deferred_registrations.clear()
    
    # Discover built-in tools
    discover_tools(force=True)
    
    # Verify built-in tools are registered
    tools = get_all_tools()
    tool_names = [t.name for t in tools]
    
    assert "shell" in tool_names
    assert "read_file" in tool_names
    assert "write_file" in tool_names
    assert "edit_file" in tool_names
    assert "list_directory" in tool_names
    assert "fetch_url" in tool_names
    assert "web_search" in tool_names
    
    # Verify tools are FunctionTool instances
    for t in tools:
        assert isinstance(t, FunctionTool)
        assert isinstance(t, Tool)


def test_plugin_discovery():
    """Test that user plugins are discovered and loaded."""
    _TOOL_REGISTRY.clear()
    _deferred_registrations.clear()
    
    # Create a temporary plugin directory
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create a plugin file
        plugin_code = '''
from picoclaw.tools import tool, SafetyLevel

@tool(safety=SafetyLevel.SAFE)
def my_custom_tool(message: str) -> str:
    """A custom plugin tool."""
    return f"Custom: {message}"
'''
        plugin_path = Path(tmpdir) / "my_plugin.py"
        plugin_path.write_text(plugin_code)
        
        # Discover tools including the plugin
        discover_tools(plugins_dir=tmpdir, force=True)
        
        # Verify the custom tool is registered
        custom_tool = get_tool("my_custom_tool")
        assert custom_tool is not None
        assert custom_tool.name == "my_custom_tool"
        assert custom_tool.safety_level == SafetyLevel.SAFE
        
        # Verify it works
        result = custom_tool.execute(message="hello")
        assert result == "Custom: hello"


def test_tool_decorator_schema_generation():
    """Test that the @tool decorator generates correct JSON schemas."""
    _deferred_registrations.clear()
    
    @tool(safety=SafetyLevel.MODERATE, name="custom_name")
    def my_func(required_str: str, optional_int: int = 42, flag: bool = False) -> str:
        """My function description."""
        return "ok"
    
    assert my_func.name == "custom_name"
    assert my_func.description == "My function description."
    
    params = my_func.parameters
    assert params["type"] == "object"
    assert "required_str" in params["properties"]
    assert "optional_int" in params["properties"]
    assert "flag" in params["properties"]
    
    assert params["properties"]["required_str"]["type"] == "string"
    assert params["properties"]["optional_int"]["type"] == "integer"
    assert params["properties"]["flag"]["type"] == "boolean"
    
    assert "required_str" in params["required"]
    assert "optional_int" not in params["required"]
    assert "flag" not in params["required"]
