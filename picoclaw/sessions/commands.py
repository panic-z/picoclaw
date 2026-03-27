from dataclasses import dataclass

from picoclaw.core.message import Message
from .store import SessionStore
from .guard import ContextGuard
from .errors import SessionNotFoundError


@dataclass
class CommandResult:
    handled: bool
    output: str | None = None
    should_exit: bool = False
    new_messages: list[Message] | None = None


class CommandHandler:
    def __init__(
        self,
        store: SessionStore,
        guard: ContextGuard,
        messages: list[Message],
        router=None,
        memory_store=None,
        prompt_builder=None,
        skills_manager=None,
        current_agent_id: str = "default",
        heartbeat_service=None,
        cron_service=None,
        command_queue=None,
        delivery_queue=None,
        delivery_runner=None,
        resilience_runner=None,
    ):
        self.store = store
        self.guard = guard
        self.messages = messages
        self._router = router
        self.memory_store = memory_store
        self.prompt_builder = prompt_builder
        self.skills_manager = skills_manager
        self.current_agent_id = current_agent_id
        self.heartbeat_service = heartbeat_service
        self.cron_service = cron_service
        self.command_queue = command_queue
        self.delivery_queue = delivery_queue
        self.delivery_runner = delivery_runner
        self.resilience_runner = resilience_runner

    def parse(self, user_input: str) -> CommandResult:
        if not user_input.startswith("/"):
            return CommandResult(handled=False)

        parts = user_input[1:].split(maxsplit=1)
        cmd = parts[0].lower().replace("-", "_")
        args = parts[1] if len(parts) > 1 else ""

        handler = getattr(self, f"_cmd_{cmd}", None)
        if handler:
            try:
                output = handler(args)
                return CommandResult(handled=True, output=output)
            except SessionNotFoundError as e:
                return CommandResult(handled=True, output=f"Error: {e}")

        return CommandResult(
            handled=True,
            output=f"Unknown command: /{cmd}. Type /help for available commands.",
        )

    def _cmd_new(self, args: str) -> str:
        name = args.strip() or None
        session_id = self.store.create_session(name)
        self.messages.clear()
        return f"Created new session: {name or session_id}"

    def _cmd_switch(self, args: str) -> str:
        name = args.strip()
        if not name:
            return "Usage: /switch <session-name>"
        session_id = self.store.switch_session(name)
        new_messages = self.store.load_session(session_id)
        self.messages.clear()
        self.messages.extend(new_messages)
        return f"Switched to session: {self.store._index['sessions'][session_id]['name']}"

    def _cmd_list(self, args: str) -> str:
        sessions = self.store.list_sessions()
        if not sessions:
            return "No sessions found."

        lines = ["Sessions:"]
        current = self.store.get_current_session()
        for s in sorted(sessions, key=lambda x: x.updated_at, reverse=True):
            marker = " *" if s.id == current else ""
            lines.append(f"  {s.name} ({s.message_count} messages){marker}")
        return "\n".join(lines)

    def _cmd_help(self, args: str) -> str:
        return """Available commands:
  /new [name]     - Create new session
  /switch <name>  - Switch to session (prefix match)
  /list           - List all sessions
  /context        - Show context usage
  /compact        - Manually compact history
  /delete <name>  - Delete a session
  /rename <new>   - Rename current session
  /export [fmt]   - Export session (markdown/json)
  /agents         - List configured agents
  /bindings       - List route bindings
  /route <ch> <p> - Test routing for channel/peer
  /remember <fact>   - Save a fact to memory
  /recall <query>    - Search memories
  /memories [n]      - List last n memories (default 10)
  /forget <id>       - Delete a memory by ID
  /skills            - List available skills
  /prompt            - Show assembled system prompt (debug)
  /bootstrap         - Show loaded bootstrap files (debug)
  /heartbeat      - Show heartbeat status
  /trigger        - Force heartbeat run
  /cron           - List cron jobs
  /cron enable <id>  - Enable a cron job
  /cron disable <id> - Disable a cron job
  /lanes          - Show all lane stats
  /queue <lane>   - Show specific lane stats
  /generation     - Show generation counters
  /reset          - Increment all generations
  /concurrency <lane> <max> - Set lane concurrency
  /delivery       - Show delivery stats
  /delivery queue - List pending deliveries
  /delivery failed - List failed deliveries
  /delivery clear - Clear failed deliveries
  /resilience         - Show resilience stats
  /resilience cooldowns - Show profile cooldown status
  /resilience fallback  - Show fallback model chain
  /simulate-failure <type> - Arm failure (rate_limit, auth, timeout, overflow)
  /help           - Show this help"""

    def _cmd_context(self, args: str) -> str:
        usage = self.guard.get_context_usage(self.messages)
        return usage.display()

    def _cmd_compact(self, args: str) -> str:
        if len(self.messages) < 6:
            return "Not enough messages to compact."

        original_count = len(self.messages)
        compacted = self.guard.compact_history(self.messages)
        self.messages.clear()
        self.messages.extend(compacted)
        return f"Compacted history from {original_count} to {len(compacted)} messages."

    def _cmd_delete(self, args: str) -> str:
        name = args.strip()
        if not name:
            return "Usage: /delete <session-name>"
        self.store.delete_session(name)
        return f"Deleted session: {name}"

    def _cmd_rename(self, args: str) -> str:
        name = args.strip()
        if not name:
            return "Usage: /rename <new-name>"
        self.store.rename_session(name)
        return f"Renamed current session to: {name}"

    def _cmd_export(self, args: str) -> str:
        fmt = args.strip() or "markdown"
        return self.store.export_session(format=fmt)

    def _cmd_agents(self, args: str) -> str:
        if not self._router:
            return "Router not available"

        agents = self._router.get_agents()
        lines = ["Configured agents:"]
        for a in agents:
            lines.append(f"  {a.id}: {a.name} (dm_scope={a.dm_scope})")
        return "\n".join(lines)

    def _cmd_bindings(self, args: str) -> str:
        if not self._router:
            return "Router not available"

        bindings = self._router.get_bindings()
        if not bindings:
            return "No bindings configured."
        lines = ["Route bindings:"]
        for b in bindings:
            lines.append(f"  T{b.tier} {b.match_key}={b.match_value} → {b.agent_id}")
        return "\n".join(lines)

    def _cmd_remember(self, args: str) -> str:
        if not args:
            return "Usage: /remember <fact>"
        if not self.memory_store:
            return "Memory system not available."
        memory_id = self.memory_store.add(args, source="user", agent_id=self.current_agent_id)
        return f"Remembered ({memory_id}): {args}"

    def _cmd_recall(self, args: str) -> str:
        if not args:
            return "Usage: /recall <query>"
        if not self.memory_store:
            return "Memory system not available."
        results = self.memory_store.search(args, agent_id=self.current_agent_id, top_k=5)
        if not results:
            return "No memories found."
        output = "\n".join(
            f"- [{r.id}] [{r.score:.2f}] {r.text}" for r in results
        )
        return f"Found memories:\n{output}"

    def _cmd_memories(self, args: str) -> str:
        if not self.memory_store:
            return "Memory system not available."
        limit = int(args) if args.strip().isdigit() else 10
        results = self.memory_store.list_recent(agent_id=self.current_agent_id, limit=limit)
        if not results:
            return "No memories found."
        output = "\n".join(
            f"- [{r.id}] {r.timestamp.strftime('%Y-%m-%d %H:%M')} {r.text[:50]}"
            for r in results
        )
        return f"Recent memories:\n{output}"

    def _cmd_forget(self, args: str) -> str:
        if not args:
            return "Usage: /forget <memory_id>"
        if not self.memory_store:
            return "Memory system not available."
        if self.memory_store.delete(args.strip()):
            return f"Deleted memory: {args.strip()}"
        return f"Memory not found: {args.strip()}"

    def _cmd_skills(self, args: str) -> str:
        if not self.skills_manager:
            return "Skills system not available."
        skills = self.skills_manager.get_skills_for_agent(self.current_agent_id)
        if not skills:
            return "No skills found."
        output = "\n".join(f"- {s.name}: {s.description}" for s in skills)
        return f"Available skills:\n{output}"

    def _cmd_prompt(self, args: str) -> str:
        if not self.prompt_builder:
            return "Prompt builder not available."
        prompt = self.prompt_builder.build(
            agent_id=self.current_agent_id,
            channel="cli",
            user_message="(debug)",
        )
        display = prompt[:3000] + "..." if len(prompt) > 3000 else prompt
        return f"System prompt:\n{display}"

    def _cmd_bootstrap(self, args: str) -> str:
        if not self.prompt_builder:
            return "Prompt builder not available."
        files = self.prompt_builder.bootstrap.load(self.current_agent_id)
        if not files:
            return "No bootstrap files loaded."
        output = "\n".join(f"- {name}: {len(content)} chars" for name, content in files.items())
        return f"Bootstrap files:\n{output}"

    def _cmd_heartbeat(self, args: str) -> str:
        if not self.heartbeat_service:
            return "Heartbeat service not available."
        status = self.heartbeat_service.status()
        lines = [
            "Heartbeat status:",
            f"  Running: {status['running']}",
            f"  Last run: {status['last_run_at']:.0f}" if status['last_run_at'] else "  Last run: never",
            f"  Interval: {status['interval']}s",
            f"  Active hours: {status['active_hours'][0]}:00-{status['active_hours'][1]}:00",
        ]
        return "\n".join(lines)

    def _cmd_trigger(self, args: str) -> str:
        if not self.heartbeat_service:
            return "Heartbeat service not available."
        return self.heartbeat_service.trigger()

    def _cmd_cron(self, args: str) -> str:
        if not self.cron_service:
            return "Cron service not available."

        parts = args.strip().split(maxsplit=1)
        if parts and parts[0] == "enable":
            job_id = parts[1] if len(parts) > 1 else ""
            if not job_id:
                return "Usage: /cron enable <job_id>"
            if self.cron_service.enable_job(job_id):
                return f"Enabled job: {job_id}"
            return f"Job not found: {job_id}"

        if parts and parts[0] == "disable":
            job_id = parts[1] if len(parts) > 1 else ""
            if not job_id:
                return "Usage: /cron disable <job_id>"
            if self.cron_service.disable_job(job_id):
                return f"Disabled job: {job_id}"
            return f"Job not found: {job_id}"

        jobs = self.cron_service.get_jobs()
        if not jobs:
            return "No cron jobs configured."
        lines = ["Cron jobs:"]
        for j in jobs:
            status = "enabled" if j.enabled else "disabled"
            errors = f" (errors: {j.consecutive_errors})" if j.consecutive_errors else ""
            lines.append(f"  {j.id}: {j.name} [{status}] {j.schedule_kind}{errors}")
        return "\n".join(lines)

    def _cmd_lanes(self, args: str) -> str:
        if not self.command_queue:
            return "Concurrency system not available."

        stats = self.command_queue.all_stats()
        if not stats:
            return "No lanes created yet."

        lines = ["Lane status:"]
        for s in stats:
            lines.append(
                f"  {s['name']}: active={s['active']} queued={s['queued']} "
                f"max={s['max']} gen={s['generation']}"
            )
        return "\n".join(lines)

    def _cmd_queue(self, args: str) -> str:
        if not self.command_queue:
            return "Concurrency system not available."

        lane_name = args.strip()
        if not lane_name:
            return "Usage: /queue <lane_name>"

        lane = self.command_queue.get_or_create_lane(lane_name)
        s = lane.stats()
        return (
            f"Lane {s['name']}: active={s['active']} queued={s['queued']} "
            f"max={s['max']} gen={s['generation']}"
        )

    def _cmd_generation(self, args: str) -> str:
        if not self.command_queue:
            return "Concurrency system not available."

        stats = self.command_queue.all_stats()
        if not stats:
            return "No lanes created yet."

        lines = ["Generation counters:"]
        for s in stats:
            lines.append(f"  {s['name']}: {s['generation']}")
        return "\n".join(lines)

    def _cmd_reset(self, args: str) -> str:
        if not self.command_queue:
            return "Concurrency system not available."

        self.command_queue.reset_all()
        return "All lane generations incremented."

    def _cmd_concurrency(self, args: str) -> str:
        if not self.command_queue:
            return "Concurrency system not available."

        parts = args.strip().split()
        if len(parts) < 2:
            return "Usage: /concurrency <lane_name> <max>"

        lane_name = parts[0]
        try:
            max_val = int(parts[1])
        except ValueError:
            return "Max concurrency must be an integer."

        self.command_queue.set_concurrency(lane_name, max_val)
        return f"Set {lane_name} max concurrency to {max_val}."

    def _cmd_route(self, args: str) -> str:
        if not self._router:
            return "Router not available"

        parts = args.split()
        if len(parts) < 2:
            return "Usage: /route <channel> <peer_id>"

        channel, peer_id = parts[0], parts[1]
        agent_id, binding = self._router.resolve_agent(
            channel=channel, account_id="", guild_id="", peer_id=peer_id
        )

        if agent_id:
            return f"Would route to: {agent_id}"
        return "No matching binding found"

    def _cmd_delivery(self, args: str) -> str:
        if not self.delivery_runner:
            return "Delivery system not available."

        parts = args.strip().split(maxsplit=1)
        subcmd = parts[0] if parts else ""

        if subcmd == "queue":
            pending = self.delivery_queue.load_pending()
            if not pending:
                return "No pending deliveries."
            lines = ["Pending deliveries:"]
            for e in pending:
                lines.append(f"  {e.id} → {e.channel}:{e.to} (retry {e.retry_count})")
            return "\n".join(lines)

        if subcmd == "failed":
            failed = list(self.delivery_queue.failed_dir.glob("*.json"))
            if not failed:
                return "No failed deliveries."
            return f"Failed deliveries: {len(failed)}"

        if subcmd == "clear":
            for f in self.delivery_queue.failed_dir.glob("*.json"):
                f.unlink()
            return "Cleared failed deliveries."

        stats = self.delivery_runner.stats()
        return f"""Delivery stats:
  Pending: {stats['pending']}
  Attempted: {stats['attempted']}
  Succeeded: {stats['succeeded']}
  Failed: {stats['failed']}"""

    def _cmd_resilience(self, args: str) -> str:
        if not self.resilience_runner:
            return "Resilience system not available."

        parts = args.strip().split()
        subcmd = parts[0] if parts else ""

        if subcmd == "cooldowns":
            status = self.resilience_runner.profile_manager.get_cooldown_status()
            lines = ["Profile cooldowns:"]
            for s in status:
                state = f"cooling ({s['remaining']:.0f}s, {s['reason']})" if s['on_cooldown'] else "ready"
                lines.append(f"  {s['provider']}: {state}")
            return "\n".join(lines)

        if subcmd == "fallback":
            chain = [self.resilience_runner.model_id] + self.resilience_runner.fallback_models
            return f"Fallback chain: {' → '.join(chain)}"

        return self.resilience_runner.stats.summary()

    def _cmd_simulate_failure(self, args: str) -> str:
        from picoclaw.resilience import SimulatedFailure, FailoverReason
        reason_str = args.strip()
        if not reason_str:
            return "Usage: /simulate-failure <type>\nTypes: rate_limit, auth, timeout, overflow, billing"
        try:
            reason = FailoverReason(reason_str)
            SimulatedFailure.arm(reason)
            return f"Armed simulated {reason_str} failure for next API call."
        except ValueError:
            return f"Unknown failure type: {reason_str}. Use: rate_limit, auth, timeout, overflow, billing"
