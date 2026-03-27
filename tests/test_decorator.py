from picoclaw.tools.base import Tool, SafetyLevel, FunctionTool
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
