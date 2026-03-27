import json
import logging
import threading
from copy import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from picoclaw.core.config import SafetyMode
from picoclaw.core.message import Message
from picoclaw.routing.session_key import parse_agent_id
from picoclaw.tools.base import Tool, SafetyLevel

if TYPE_CHECKING:
    from picoclaw.agents.manager import AgentManager
    from picoclaw.concurrency.queue import CommandQueue
    from picoclaw.spawning.manager import SpawnManager

logger = logging.getLogger(__name__)

DEFAULT_CHILD_TOOLS = frozenset([
    "read_file", "write_file", "edit_file", "list_directory",
    "fetch_url", "web_search",
])


class SessionsSpawnTool(Tool):
    def __init__(
        self,
        spawn_manager: "SpawnManager",
        agent_manager: "AgentManager",
        command_queue: "CommandQueue",
        sessions_dir: str,
        parent_tools: dict[str, Tool],
    ):
        self._spawn_manager = spawn_manager
        self._agent_manager = agent_manager
        self._command_queue = command_queue
        self._sessions_dir = Path(sessions_dir)
        self._parent_tools = parent_tools
        # Thread-local: each LANE worker sets this before calling execute() via
        # _inject_session_key, so concurrent lanes never clobber each other.
        self._local = threading.local()

    @property
    def parent_session_key(self) -> str:
        return getattr(self._local, "parent_session_key", "")

    @parent_session_key.setter
    def parent_session_key(self, value: str) -> None:
        self._local.parent_session_key = value

    @property
    def name(self) -> str:
        return "sessions_spawn"

    @property
    def description(self) -> str:
        return (
            "Spawn a child agent to handle a sub-task asynchronously. "
            "Returns immediately with a run_id. The child's result will be "
            "announced back to you when it completes."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "The instruction for the child agent",
                },
                "agent_id": {
                    "type": "string",
                    "description": "Which agent to spawn (defaults to current agent)",
                },
                "extra_tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Additional tool names to grant beyond safe defaults",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Hard timeout in seconds (default 300)",
                },
            },
            "required": ["task"],
        }

    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.MODERATE

    def execute(self, **kwargs) -> str:
        if not self.parent_session_key:
            return json.dumps({"status": "error", "reason": "parent_session_key not set"})
        task = kwargs["task"]
        agent_id = kwargs.get("agent_id") or parse_agent_id(self.parent_session_key)
        extra_tools = kwargs.get("extra_tools", [])
        timeout_seconds = int(kwargs.get("timeout_seconds", 300))
        if timeout_seconds <= 0:
            timeout_seconds = 300

        # Validate extra_tools
        for tool_name in extra_tools:
            if tool_name not in self._parent_tools:
                return json.dumps({
                    "status": "rejected",
                    "reason": f"Tool '{tool_name}' not available to parent agent",
                })

        # Validate limits
        try:
            record = self._spawn_manager.spawn(
                parent_session_key=self.parent_session_key,
                agent_id=agent_id,
                task=task,
                timeout_seconds=timeout_seconds,
            )
        except ValueError as e:
            return json.dumps({"status": "rejected", "reason": str(e)})

        # Build filtered tool list — shallow-copy each instance so concurrent
        # children never share mutable per-instance state (caches, cursors, etc.).
        child_tool_names = set(DEFAULT_CHILD_TOOLS) | set(extra_tools)
        depth = self._spawn_manager.current_depth(record.child_session_key)
        if depth < self._spawn_manager._max_depth:
            child_tool_names.add("sessions_spawn")
        filtered_tools = [
            _copy_tool(t) for name, t in self._parent_tools.items()
            if name in child_tool_names
        ]

        # Build child work closure
        child_session_key = record.child_session_key
        run_id = record.run_id
        spawn_manager = self._spawn_manager
        agent_manager = self._agent_manager
        sessions_dir = self._sessions_dir

        def child_work():
            _run_child(
                spawn_manager=spawn_manager,
                agent_manager=agent_manager,
                sessions_dir=sessions_dir,
                child_session_key=child_session_key,
                run_id=run_id,
                agent_id=agent_id,
                task=task,
                filtered_tools=filtered_tools,
            )

        from picoclaw.concurrency.queue import LANE_SUBAGENT
        self._command_queue.enqueue(LANE_SUBAGENT, child_work)

        return json.dumps({
            "status": "accepted",
            "run_id": record.run_id,
            "child_session_key": record.child_session_key,
        })


def _copy_tool(tool: Any) -> Any:
    """Shallow-copy a tool instance for child-agent isolation.

    - Re-initialises threading.local storage so each child thread starts clean.
    - Shallow-copies any mutable collection attributes (dict, list, set) so that
      appends/inserts in the child don't mutate the parent tool's state.
      Collection *values* that are Tool instances are also copied one level deep
      so grandchild spawns get isolated tool references rather than the original
      singletons.
      (Shared singletons such as _spawn_manager remain shared intentionally.)
    """
    t = copy(tool)
    if hasattr(t, "_local"):
        t._local = threading.local()
    for attr, val in list(vars(t).items()):
        if isinstance(val, dict):
            # Copy the dict; also copy Tool values so nested tool refs are isolated.
            setattr(t, attr, {
                k: (copy(v) if isinstance(v, Tool) else v)
                for k, v in val.items()
            })
        elif isinstance(val, list):
            setattr(t, attr, [
                copy(v) if isinstance(v, Tool) else v
                for v in val
            ])
        elif isinstance(val, set):
            setattr(t, attr, set(val))
    return t


def _run_child(
    spawn_manager: "SpawnManager",
    agent_manager: "AgentManager",
    sessions_dir: Path,
    child_session_key: str,
    run_id: str,
    agent_id: str,
    task: str,
    filtered_tools: list[Tool],
) -> None:
    """Execute child agent work on the subagent lane."""
    from picoclaw.core.loop import AgentLoop, MaxIterationsError
    from picoclaw.sessions import SessionStore

    agent_loop = None
    try:
        # Isolated session store — each child gets its own subdirectory so
        # concurrent children never share the same index.json file.
        child_store = SessionStore(sessions_dir / "subagent" / run_id)
        child_session_id = child_store.get_or_create_session(child_session_key)
        child_store.load_session(child_session_id)

        # Get agent config and provider
        agent_config = agent_manager.get_config(agent_id)
        if not agent_config:
            agent_config = agent_manager.get_config("default")
        provider = agent_manager._get_or_create_provider(agent_config)

        # Build minimal config
        child_config = copy(agent_manager._global_config)
        child_config.safety_mode = SafetyMode.YOLO
        preamble = "You are a sub-agent delegated a specific task. Complete it thoroughly, then provide your final answer."
        personality = agent_config.system_prompt() if agent_config else ""
        child_config.system_prompt = f"{preamble}\n\n{personality}" if personality else preamble

        # Create loop with no PromptBuilder
        agent_loop = AgentLoop(
            config=child_config,
            provider=provider,
            prompt_builder=None,
            agent_id=agent_id,
            channel="internal",
        )
        for tool in filtered_tools:
            agent_loop.register_tool(tool)

        # Give child's copy of SessionsSpawnTool its own session key so that
        # grandchild spawns carry the correct parent key.
        for tool in agent_loop.tools.values():
            if isinstance(tool, SessionsSpawnTool):
                tool.parent_session_key = child_session_key

        # Run — catch MaxIterationsError here where agent_loop is guaranteed in scope
        try:
            response = agent_loop.run(task, confirm_callback=lambda _: True)
        except MaxIterationsError:
            last_msg = ""
            for m in reversed(agent_loop.messages):
                if m.role == "assistant" and m.content:
                    last_msg = m.content
                    break
            spawn_manager.on_failed(run_id, f"Max iterations reached. Last output: {last_msg}")
            return

        # Summary pass — skip if the timer already fired to avoid wasting tokens.
        if not spawn_manager.is_cancelled(run_id):
            try:
                summary_messages = [
                    Message(role="system", content="Summarize the work you just completed."),
                    Message(
                        role="user",
                        content=(
                            f"Original task: {task}\n\n"
                            f"Your response: {response}\n\n"
                            "Summarize what you did and your final answer in 2-3 paragraphs."
                        ),
                    ),
                ]
                summary_response = provider.chat(summary_messages, tools=[])
                result = summary_response.content or response
            except Exception:
                logger.warning(f"Summary pass failed for run_id={run_id}, using raw response")
                result = response
        else:
            result = response

        # Persist and announce (on_complete will no-op if already cancelled/timed_out)
        child_store.save_turn(agent_loop.messages)
        spawn_manager.on_complete(run_id, result)

    except Exception as e:
        logger.exception(f"Child agent failed for run_id={run_id}")
        spawn_manager.on_failed(run_id, f"{type(e).__name__}: {e}")
