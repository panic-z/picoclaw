from typing import Callable, TYPE_CHECKING
from picoclaw.core.message import Message, ToolResult
from .classifier import FailoverReason, classify_failure, COOLDOWNS
from .profiles import ProfileManager, AuthProfile
from .stats import ResilienceStats, SimulatedFailure
from .fallback import get_fallback_chain

if TYPE_CHECKING:
    from picoclaw.providers.base import LLMProvider
    from picoclaw.tools.base import Tool

MAX_OVERFLOW_COMPACTION = 3


class ResilienceRunner:
    def __init__(
        self,
        profile_manager: ProfileManager,
        provider_factory: Callable[[str, str], "LLMProvider"],
        model_id: str,
        fallback_models: list[str],
        max_iterations: int = 20,
    ):
        self.profile_manager = profile_manager
        self.provider_factory = provider_factory
        self.model_id = model_id
        self.fallback_models = fallback_models or get_fallback_chain(model_id)
        self.max_iterations = max_iterations
        self.stats = ResilienceStats()

    def run(
        self,
        provider_name: str,
        system: str,
        messages: list[Message],
        tools: list["Tool"],
    ) -> tuple[Message, list[Message]]:
        models_to_try = [self.model_id] + self.fallback_models

        for model in models_to_try:
            result = self._try_model(provider_name, model, system, messages, tools)
            if result is not None:
                if model != self.model_id:
                    self.stats.increment_fallback_uses()
                return result

        raise RuntimeError("all profiles and fallbacks exhausted")

    def _try_model(self, provider_name, model, system, messages, tools):
        profiles = [p for p in self.profile_manager.profiles if p.provider == provider_name]

        for _ in range(len(profiles)):
            profile = self.profile_manager.select_profile(provider_name)
            if profile is None:
                break

            provider = self.provider_factory(profile.api_key, model)
            result = self._try_with_overflow_recovery(provider, profile, system, messages, tools)
            if result is not None:
                return result

        return None

    def _try_with_overflow_recovery(self, provider, profile, system, messages, tools):
        layer2_messages = list(messages)

        for compact_attempt in range(MAX_OVERFLOW_COMPACTION):
            try:
                result, layer2_messages = self._run_attempt(provider, system, layer2_messages, tools)
                self.profile_manager.mark_success(profile)
                self.stats.increment_successes()
                return result, layer2_messages
            except Exception as exc:
                self.stats.increment_attempts()
                reason = classify_failure(exc)
                self.stats.record_failure(reason)

                if reason == FailoverReason.overflow:
                    self.stats.increment_compactions()
                    if compact_attempt == 0:
                        layer2_messages = self._truncate_tool_results(layer2_messages)
                    else:
                        layer2_messages = self._compact_history(layer2_messages, provider)
                    continue
                else:
                    cooldown = COOLDOWNS.get(reason, 30.0)
                    self.profile_manager.mark_failure(profile, reason, cooldown)
                    return None

        return None

    def _run_attempt(self, provider, system, messages, tools):
        SimulatedFailure.check_and_raise()

        current_messages = list(messages)
        iteration = 0

        while iteration < self.max_iterations:
            iteration += 1
            response = provider.chat(current_messages, tools)
            current_messages.append(response)

            if not response.tool_calls:
                return response, current_messages

            for tc in response.tool_calls:
                result = self._execute_tool(tc, tools)
                current_messages.append(Message(role="tool", content=result.content, tool_call_id=result.tool_call_id))

        raise RuntimeError("Tool-use loop exceeded max iterations")

    def _execute_tool(self, tc, tools):
        tools_dict = {t.name: t for t in tools}
        tool = tools_dict.get(tc.name)
        if not tool:
            return ToolResult(tc.id, f"Unknown tool: {tc.name}", is_error=True)
        try:
            result = tool.execute(**tc.arguments)
            return ToolResult(tc.id, result)
        except Exception as e:
            return ToolResult(tc.id, f"Error: {e}", is_error=True)

    def _truncate_tool_results(self, messages: list[Message]) -> list[Message]:
        result = []
        for msg in messages:
            if msg.role == "tool" and msg.content and len(msg.content) > 5000:
                truncated = Message(
                    role=msg.role, content=msg.content[:2000] + "\n...[truncated]", tool_call_id=msg.tool_call_id
                )
                result.append(truncated)
            else:
                result.append(msg)
        return result

    def _compact_history(self, messages: list[Message], provider) -> list[Message]:
        if len(messages) < 6:
            return messages
        keep_count = max(4, int(len(messages) * 0.2))
        compress_count = max(2, len(messages) - keep_count)
        old_text = "\n".join(f"{m.role}: {m.content or ''}" for m in messages[:compress_count])
        summary_msg = [Message(role="user", content=f"Summarize concisely:\n{old_text}")]
        summary_resp = provider.chat(summary_msg, [])
        summary = summary_resp.content or "Unable to summarize"
        result = [Message(role="system", content=f"[Previous summary]\n{summary}")]
        result.extend(messages[compress_count:])
        return result
