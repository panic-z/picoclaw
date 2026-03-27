import logging

from picoclaw.core.message import Message
from picoclaw.providers.base import LLMProvider
from .tokens import TokenCounter, ContextUsage

logger = logging.getLogger(__name__)


class ContextGuard:
    """Provides context utilities for token counting and history compaction."""

    def __init__(self, token_counter: TokenCounter, provider: LLMProvider | None):
        self.token_counter = token_counter
        self.provider = provider

    def get_context_usage(self, messages: list[Message]) -> ContextUsage:
        return self.token_counter.get_usage(messages)

    def compact_history(self, messages: list[Message]) -> list[Message]:
        if len(messages) < 6:
            return messages

        # Skip system message if present
        start_idx = 1 if messages and messages[0].role == "system" else 0
        system_msg = messages[0] if start_idx == 1 else None

        working_messages = messages[start_idx:]

        # Keep recent 20% (minimum 4)
        keep_count = max(4, int(len(working_messages) * 0.2))

        # Compress oldest 50% (minimum 2)
        compress_count = max(2, int(len(working_messages) * 0.5))
        compress_count = min(compress_count, len(working_messages) - keep_count)

        if compress_count < 2:
            return messages

        # Serialize old messages
        old_text = self._serialize_for_summary(working_messages[:compress_count])

        # Generate summary
        summary = self._generate_summary(old_text)

        # Build result
        recent = working_messages[compress_count:]
        result = []

        if system_msg:
            result.append(Message(
                role="system",
                content=f"{system_msg.content}\n\n[Previous conversation summary]\n{summary}"
            ))
        else:
            result.append(Message(
                role="system",
                content=f"[Previous conversation summary]\n{summary}"
            ))

        result.extend(recent)
        return result

    def _serialize_for_summary(self, messages: list[Message]) -> str:
        lines = []
        for msg in messages:
            lines.append(f"{msg.role.upper()}: {msg.content or ''}")
        return "\n".join(lines)

    def _generate_summary(self, text: str) -> str:
        if self.provider is None:
            return "(Summary unavailable - no LLM provider configured)"
        
        summary_prompt = f"Summarize this conversation concisely, preserving key facts and context:\n\n{text}"

        summary_messages = [Message(role="user", content=summary_prompt)]
        response = self.provider.chat(summary_messages, [])
        return response.content or "Unable to generate summary"
