import logging
import threading
from dataclasses import dataclass

from picoclaw.core.message import Message

logger = logging.getLogger(__name__)

CONTEXT_LIMITS = {
    "claude-sonnet-4-20250514": 200_000,
    "claude-3-5-sonnet": 200_000,
    "claude-3-opus": 200_000,
    "gpt-4o": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    "default": 100_000,
}


@dataclass
class ContextUsage:
    used_tokens: int
    max_tokens: int

    @property
    def percentage(self) -> float:
        return (self.used_tokens / self.max_tokens) * 100 if self.max_tokens else 0

    def display(self) -> str:
        bar_width = 30
        filled = int(bar_width * self.percentage / 100)
        bar = "#" * filled + "-" * (bar_width - filled)
        return f"Context usage: ~{self.used_tokens:,} / {self.max_tokens:,} tokens\n[{bar}] {self.percentage:.1f}%"


class TokenCounter:
    def __init__(self, provider: str, model: str):
        self.provider = provider
        self.model = model
        self._lock = threading.Lock()
        self._tiktoken_encoding = None

    def count_text(self, text: str) -> int:
        if self.provider == "openai":
            return self._count_tiktoken(text)
        return self._count_heuristic(text)

    def count_messages(self, messages: list[Message]) -> int:
        total = 0
        for msg in messages:
            if msg.content:
                total += self.count_text(msg.content)
            if msg.tool_calls:
                for tc in msg.tool_calls:
                    total += self.count_text(str(tc.arguments))
        return total

    def get_context_limit(self) -> int:
        return CONTEXT_LIMITS.get(self.model, CONTEXT_LIMITS["default"])

    def get_usage(self, messages: list[Message]) -> ContextUsage:
        return ContextUsage(
            used_tokens=self.count_messages(messages),
            max_tokens=self.get_context_limit(),
        )

    def _count_heuristic(self, text: str) -> int:
        return len(text) // 4

    def _count_tiktoken(self, text: str) -> int:
        try:
            with self._lock:
                if self._tiktoken_encoding is None:
                    import tiktoken

                    try:
                        self._tiktoken_encoding = tiktoken.encoding_for_model(self.model)
                    except KeyError:
                        self._tiktoken_encoding = tiktoken.get_encoding("cl100k_base")
                encoding = self._tiktoken_encoding
            return len(encoding.encode(text))
        except Exception as e:
            logger.warning(f"tiktoken failed, using heuristic: {e}")
            return self._count_heuristic(text)
