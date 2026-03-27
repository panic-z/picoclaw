from typing import Iterator
import json

import openai

from .base import LLMProvider, StreamChunk
from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool


class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "gpt-4o", timeout: float = 120.0):
        self.client = openai.OpenAI(api_key=api_key, timeout=timeout)
        self.model = model

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        # First pass: remove orphaned tool messages
        cleaned_messages = self._remove_orphaned_tool_messages(messages)
        
        converted = []
        for msg in cleaned_messages:
            if msg.role == "system":
                converted.append({"role": "system", "content": msg.content})
            elif msg.role == "user":
                converted.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                entry = {"role": "assistant"}
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                # OpenAI requires assistant messages to have content OR tool_calls
                # Always include content, use empty string if None
                entry["content"] = msg.content or ""
                converted.append(entry)
            elif msg.role == "tool":
                converted.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id,
                        "content": msg.content,
                    }
                )
        return converted
    
    def _remove_orphaned_tool_messages(self, messages: list[Message]) -> list[Message]:
        """Remove tool messages that don't have a preceding assistant message with tool_calls."""
        cleaned = []
        expected_tool_call_ids = set()
        
        for msg in messages:
            if msg.role == "assistant" and msg.tool_calls:
                # Track which tool_call_ids we're expecting responses for
                expected_tool_call_ids = {tc.id for tc in msg.tool_calls}
                cleaned.append(msg)
            elif msg.role == "tool":
                # Only keep tool messages if we're expecting them
                if msg.tool_call_id in expected_tool_call_ids:
                    cleaned.append(msg)
                    expected_tool_call_ids.discard(msg.tool_call_id)
                # Otherwise skip this orphaned tool message
            else:
                # Non-tool messages reset the expectation
                if msg.role != "assistant":
                    expected_tool_call_ids.clear()
                cleaned.append(msg)
        
        return cleaned

    def _convert_tools(self, tools: list[Tool]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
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
        
        if not response.choices:
            raise ValueError("OpenAI API returned no choices")
        
        choice = response.choices[0].message

        tool_calls = None
        if choice.tool_calls:
            tool_calls = [
                ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments),
                )
                for tc in choice.tool_calls
            ]

        return Message(
            role="assistant",
            content=choice.content,
            tool_calls=tool_calls,
        )

    def chat_stream(
        self, messages: list[Message], tools: list[Tool]
    ) -> Iterator[StreamChunk]:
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
            if chunk.choices and chunk.choices[0].delta.content:
                yield StreamChunk(content=chunk.choices[0].delta.content)
        yield StreamChunk(is_final=True)
