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
