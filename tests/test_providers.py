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
        tool_calls=[ToolCall(id="1", name="shell", arguments={"command": "ls"})],
    )
    assert asst_msg.tool_calls[0].name == "shell"

    # Tool result
    tool_msg = Message(role="tool", content="file.txt", tool_call_id="1")
    assert tool_msg.tool_call_id == "1"
