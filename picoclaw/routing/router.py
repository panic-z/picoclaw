import time
from typing import Callable, TYPE_CHECKING

import threading

from picoclaw.channels.base import InboundMessage
from picoclaw.concurrency.queue import LANE_MEMORY
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.routing.session_key import build_session_key, parse_agent_id

if TYPE_CHECKING:
    from picoclaw.agents.config import AgentConfig
    from picoclaw.agents.manager import AgentManager
    from picoclaw.sessions import SessionStore
    from picoclaw.tools.base import Tool


class Router:
    def __init__(
        self,
        binding_table: BindingTable,
        agent_manager: "AgentManager",
        store: "SessionStore",
        tools: list["Tool"],
        command_handler_factory: Callable,
        command_queue=None,
    ):
        self._binding_table = binding_table
        self._agent_manager = agent_manager
        self._store = store
        self._tools = tools
        self._command_handler_factory = command_handler_factory
        self._command_queue = command_queue
        self._memory_extractor = None
        self._pattern_tracker = None
        self._sentiment_signal = None
        # Per-session-key locks: ensure load+run+save is atomic for each session,
        # preventing LANE_MAIN and LANE_ANNOUNCE from concurrently corrupting history.
        # Plain dict: entries are never removed, but unique session keys are naturally
        # bounded by the real number of distinct users/sessions in a deployment.
        self._session_locks: dict[str, threading.Lock] = {}
        self._session_locks_mutex = threading.Lock()

    def get_agents(self) -> list["AgentConfig"]:
        """Get all configured agents."""
        return self._agent_manager.list_agents()

    def get_bindings(self) -> list[Binding]:
        """Get all route bindings."""
        return self._binding_table.list_bindings()

    def resolve_agent(
        self, channel: str, account_id: str, guild_id: str, peer_id: str
    ) -> tuple[str | None, Binding | None]:
        """Resolve which agent should handle a message."""
        return self._binding_table.resolve(channel, account_id, guild_id, peer_id)

    def route(self, inbound: InboundMessage) -> str:
        if inbound.target_session_key:
            return self._route_announce(inbound)

        agent_id, _ = self._binding_table.resolve(
            channel=inbound.channel,
            account_id=inbound.account_id,
            guild_id=inbound.raw.get("guild_id", ""),
            peer_id=inbound.peer_id,
        )
        agent_id = agent_id or "default"

        agent_config = self._agent_manager.get_config(agent_id)
        if not agent_config:
            agent_config = self._agent_manager.get_config("default")

        dm_scope = agent_config.dm_scope if agent_config else "per-peer"

        session_key = build_session_key(
            agent_id=agent_id,
            channel=inbound.channel,
            account_id=inbound.account_id,
            peer_id=inbound.peer_id,
            dm_scope=dm_scope,
        )

        with self._get_session_lock(session_key):
            session_id = self._store.get_or_create_session(session_key)
            messages = self._store.load_session(session_id)

            # Pass agent_id to command handler factory
            commands = self._command_handler_factory(messages, agent_id=agent_id)
            result = commands.parse(inbound.text)
            if result.handled:
                return result.output or ""

            # Pass channel to agent loop
            agent = self._agent_manager.create_agent_loop(
                agent_id, self._tools, channel=inbound.channel
            )
            self._inject_session_key(agent, session_key)
            if messages:
                agent.messages = messages
            response = agent.run(inbound.text)
            self._store.save_turn(agent.messages)

            # Record interaction for pattern tracking (after save_turn to maintain ordering)
            if self._pattern_tracker and self._sentiment_signal and inbound.text is not None:
                sentiment_score = self._sentiment_signal.score(
                    inbound.text,
                    avg_length=float(self._pattern_tracker.get_response_style().get("avg_length", 100)),
                )
                self._pattern_tracker.record_interaction(
                    timestamp=time.time(),
                    channel=inbound.channel,
                    response_time_seconds=None,
                    message_length=len(inbound.text),
                    sentiment_signal=sentiment_score,
                )

            _sync_extraction = None
            # Commands return early above via result.handled; no startswith("/") check needed.
            if self._memory_extractor:
                _user_text = inbound.text
                _response = response
                _agent_id = agent_id
                if self._command_queue:
                    self._command_queue.enqueue(
                        LANE_MEMORY,
                        lambda: self._memory_extractor.extract_and_save(
                            user_message=_user_text,
                            agent_response=_response,
                            agent_id=_agent_id,
                        ),
                    )
                else:
                    # Capture args for sync fallback — will run outside session lock
                    _sync_extraction = (_user_text, _response, _agent_id)

        # Sync fallback (test-only path) — runs outside session lock to avoid
        # holding the lock during an LLM API call.
        if _sync_extraction:
            self._memory_extractor.extract_and_save(
                user_message=_sync_extraction[0],
                agent_response=_sync_extraction[1],
                agent_id=_sync_extraction[2],
            )

        return response

    def _get_session_lock(self, session_key: str) -> threading.Lock:
        """Return (creating if needed) the per-session serialisation lock."""
        with self._session_locks_mutex:
            if session_key not in self._session_locks:
                self._session_locks[session_key] = threading.Lock()
            return self._session_locks[session_key]

    def set_memory_extractor(self, extractor) -> None:
        """Register a MemoryExtractor to run after each real user turn."""
        self._memory_extractor = extractor

    def set_pattern_tracker(self, tracker, sentiment_signal) -> None:
        """Register PatternTracker and SentimentSignal for interaction recording."""
        self._pattern_tracker = tracker
        self._sentiment_signal = sentiment_signal

    def _inject_session_key(self, agent_loop, session_key: str) -> None:
        """Set parent_session_key on SessionsSpawnTool if registered."""
        try:
            from picoclaw.tools.builtin.spawning import SessionsSpawnTool
        except ImportError:
            return  # spawning module not yet installed — tool is optional
        for tool in agent_loop.tools.values():
            if isinstance(tool, SessionsSpawnTool):
                tool.parent_session_key = session_key

    def _route_announce(self, inbound: InboundMessage) -> str:
        """Route an announce message directly to a parent session."""
        session_key = inbound.target_session_key
        agent_id = parse_agent_id(session_key)

        with self._get_session_lock(session_key):
            session_id = self._store.get_or_create_session(session_key)
            messages = self._store.load_session(session_id)

            agent = self._agent_manager.create_agent_loop(
                agent_id, self._tools, channel="internal"
            )
            self._inject_session_key(agent, session_key)
            if messages:
                agent.messages = messages
            # Auto-approve tool confirmations — no human present on the announce lane.
            response = agent.run(inbound.text, confirm_callback=lambda _: True)

            self._store.save_turn(agent.messages)
            return response
