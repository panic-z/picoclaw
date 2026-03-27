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

    ft1 = FunctionTool(
        fn=lambda: "", name="tool1", description="", parameters={}, safety_level=SafetyLevel.SAFE
    )
    ft2 = FunctionTool(
        fn=lambda: "", name="tool2", description="", parameters={}, safety_level=SafetyLevel.SAFE
    )

    register(ft1)
    register(ft2)

    tools = get_all_tools()
    assert len(tools) == 2
    assert ft1 in tools
    assert ft2 in tools
