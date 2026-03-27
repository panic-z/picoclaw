from typing import Callable, TYPE_CHECKING

from picoclaw.core.config import Config, SafetyMode
from picoclaw.core.message import Message, ToolCall, ToolResult
from picoclaw.providers.base import LLMProvider
from picoclaw.tools.base import Tool, SafetyLevel

if TYPE_CHECKING:
    from picoclaw.core.prompt_builder import PromptBuilder
    from picoclaw.resilience import ResilienceRunner


class MaxIterationsError(Exception):
    pass


class AgentLoop:
    def __init__(
        self,
        config: Config,
        provider: LLMProvider,
        prompt_builder: "PromptBuilder | None" = None,
        agent_id: str = "default",
        channel: str = "cli",
        resilience_runner: "ResilienceRunner | None" = None,
    ):
        self.config = config
        self.provider = provider
        self.prompt_builder = prompt_builder
        self.agent_id = agent_id
        self.channel = channel
        self.resilience_runner = resilience_runner
        self._provider_name = "openai"
        self.tools: dict[str, Tool] = {}
        self.messages: list[Message] = []
        if not prompt_builder and config.system_prompt:
            self.messages.append(Message(role="system", content=config.system_prompt))

    def register_tool(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def run(self, user_input: str, confirm_callback: Callable[[ToolCall], bool] | None = None) -> str:
        messages_snapshot = list(self.messages)

        try:
            # Rebuild system prompt each turn for auto-recall
            if self.prompt_builder:
                system_prompt = self.prompt_builder.build(
                    agent_id=self.agent_id,
                    channel=self.channel,
                    user_message=user_input,
                )
                if self.messages and self.messages[0].role == "system":
                    self.messages[0] = Message(role="system", content=system_prompt)
                else:
                    self.messages.insert(0, Message(role="system", content=system_prompt))

            self.messages.append(Message(role="user", content=user_input))

            if self.resilience_runner:
                system_prompt = self.messages[0].content if self.messages and self.messages[0].role == "system" else ""
                non_system = [m for m in self.messages if m.role != "system"]
                response, updated = self.resilience_runner.run(
                    provider_name=self._provider_name,
                    system=system_prompt,
                    messages=non_system,
                    tools=list(self.tools.values()),
                )
                self.messages = ([self.messages[0]] if self.messages and self.messages[0].role == "system" else []) + updated
                return response.content or ""

            for _ in range(self.config.max_iterations):
                response = self.provider.chat(self.messages, list(self.tools.values()))
                self.messages.append(response)

                if not response.tool_calls:
                    return response.content or ""

                for tc in response.tool_calls:
                    if self._requires_confirmation(tc):
                        if confirm_callback and not confirm_callback(tc):
                            result = ToolResult(tc.id, "User declined", is_error=True)
                        else:
                            result = self._execute_tool(tc)
                    else:
                        result = self._execute_tool(tc)

                    self.messages.append(Message(
                        role="tool",
                        content=result.content,
                        tool_call_id=result.tool_call_id
                    ))

            raise MaxIterationsError("Max iterations reached")

        except MaxIterationsError:
            self.messages = messages_snapshot
            return "I was unable to complete this task within the allowed number of steps. Please try rephrasing or breaking it into smaller steps."
        except Exception:
            self.messages = messages_snapshot
            raise

    def _requires_confirmation(self, tc: ToolCall) -> bool:
        tool = self.tools.get(tc.name)
        if not tool:
            return True
        if self.config.safety_mode == SafetyMode.YOLO:
            return False
        if self.config.safety_mode == SafetyMode.PARANOID:
            return True
        return tool.safety_level != SafetyLevel.SAFE

    def _execute_tool(self, tc: ToolCall) -> ToolResult:
        tool = self.tools.get(tc.name)
        if not tool:
            return ToolResult(tc.id, f"Unknown tool: {tc.name}", is_error=True)
        try:
            result = tool.execute(**tc.arguments)
            return ToolResult(tc.id, result)
        except Exception as e:
            return ToolResult(tc.id, f"Error: {e}", is_error=True)
