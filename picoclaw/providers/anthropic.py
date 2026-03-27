from typing import Iterator

import anthropic
import httpx

from .base import LLMProvider, StreamChunk
from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool


class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514"):
        self.client = anthropic.Anthropic(
            api_key=api_key,
            timeout=httpx.Timeout(120.0, connect=10.0),
        )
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
                # Anthropic requires non-empty content
                if not content:
                    content.append({"type": "text", "text": ""})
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
