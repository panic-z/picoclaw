from abc import ABC, abstractmethod
from typing import Iterator
from dataclasses import dataclass

from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import Tool


@dataclass
class StreamChunk:
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    is_final: bool = False


class LLMProvider(ABC):
    @abstractmethod
    def chat(self, messages: list[Message], tools: list[Tool]) -> Message:
        pass

    @abstractmethod
    def chat_stream(self, messages: list[Message], tools: list[Tool]) -> Iterator[StreamChunk]:
        pass
