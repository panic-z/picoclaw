import time
import threading
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from picoclaw.core.message import Message
from picoclaw.concurrency import CommandQueue, LANE_HEARTBEAT

if TYPE_CHECKING:
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.core.config import Config
    from picoclaw.gateway.server import Gateway
    from picoclaw.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class HeartbeatService:
    def __init__(
        self,
        command_queue: CommandQueue,
        gateway: "Gateway",
        config: "Config",
        bootstrap_loader: "BootstrapLoader",
        memory_store: "MemoryStore",
        base_dir: Path = Path(".picoclaw"),
        interval: int = 60,
        active_hours: tuple[int, int] = (8, 22),
        channel: str = "heartbeat",
        delivery_queue=None,
        event_bus=None,
        standing_order_mgr=None,
        delivery_router=None,
    ):
        self.command_queue = command_queue
        self.gateway = gateway
        self.config = config
        self.bootstrap_loader = bootstrap_loader
        self.memory_store = memory_store
        self.base_dir = base_dir
        self.interval = interval
        self.active_hours = active_hours
        self.channel = channel
        self._delivery_queue = delivery_queue
        self._event_bus = event_bus
        self._standing_order_mgr = standing_order_mgr
        self._delivery_router = delivery_router

        self._lock = threading.Lock()
        self._running = False
        self._last_run_at: float = 0
        self._last_output: str = ""
        self._shutdown = threading.Event()
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._provider = None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    @running.setter
    def running(self, value: bool) -> None:
        with self._lock:
            self._running = value

    @property
    def last_run_at(self) -> float:
        with self._lock:
            return self._last_run_at

    @last_run_at.setter
    def last_run_at(self, value: float) -> None:
        with self._lock:
            self._last_run_at = value

    def should_run(self) -> tuple[bool, str]:
        heartbeat_path = self.base_dir / "HEARTBEAT.md"
        if not heartbeat_path.exists():
            return False, "HEARTBEAT.md not found"
        if not heartbeat_path.read_text(encoding="utf-8").strip():
            return False, "HEARTBEAT.md is empty"

        with self._lock:
            if self._running:
                return False, "already running"

            elapsed = time.time() - self._last_run_at
            if elapsed < self.interval:
                remaining = self.interval - elapsed
                return False, f"interval not elapsed ({remaining:.0f}s remaining)"

        hour = datetime.now().hour
        s, e = self.active_hours
        if s <= e:
            in_hours = s <= hour < e
        else:
            in_hours = not (e <= hour < s)
        if not in_hours:
            return False, f"outside active hours ({s}:00-{e}:00)"

        return True, "all checks passed"

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self._running,
                "last_run_at": self._last_run_at,
                "interval": self.interval,
                "active_hours": self.active_hours,
            }

    def get_status(self) -> dict:
        """Return full status including instruction preview."""
        heartbeat_path = self.base_dir / "HEARTBEAT.md"
        instruction = ""
        if heartbeat_path.exists():
            instruction = heartbeat_path.read_text(encoding="utf-8").strip()

        with self._lock:
            return {
                "running": self._running,
                "last_run_at": self._last_run_at,
                "interval": self.interval,
                "active_hours": self.active_hours,
                "instruction": instruction,
            }

    def set_interval(self, seconds: int) -> None:
        """Set heartbeat interval (session-only). Minimum 10 seconds."""
        if seconds < 10:
            raise ValueError(f"Interval minimum is 10 seconds, got {seconds}")
        self.interval = seconds

    def set_active_hours(self, hours: str) -> None:
        """Parse 'H-H' string and set active hours (session-only)."""
        parts = hours.split("-")
        if len(parts) != 2:
            raise ValueError(f"Invalid active hours format '{hours}': expected 'H-H' (e.g. '8-22')")
        try:
            start, end = int(parts[0]), int(parts[1])
        except ValueError:
            raise ValueError(f"Invalid active hours format '{hours}': hours must be integers")
        if not (0 <= start <= 23 and 0 <= end <= 23):
            raise ValueError(f"Invalid active hours '{hours}': hours must be 0-23, got {start}-{end}")
        self.active_hours = (start, end)

    def set_instruction(self, text: str) -> None:
        """Overwrite HEARTBEAT.md with new instruction (persisted)."""
        heartbeat_path = self.base_dir / "HEARTBEAT.md"
        heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        heartbeat_path.write_text(text, encoding="utf-8")

    def _build_triage_prompt(self) -> str:
        """Build the triage prompt with events, standing orders, and instructions."""
        parts = []

        hb_file = self.base_dir / "HEARTBEAT.md"
        if hb_file.exists():
            instruction = hb_file.read_text(encoding="utf-8").strip()
            if instruction:
                parts.append(f"## Instructions\n{instruction}")

        events_section = self._build_events_section()
        parts.append(events_section)

        orders_section = self._build_orders_section()
        parts.append(orders_section)

        parts.append(
            "\nDecide: What should be surfaced to the user right now? "
            "What can wait? If nothing warrants attention, respond with HEARTBEAT_OK."
        )

        return "\n\n".join(parts)

    def _build_events_section(self) -> str:
        """Drain events from bus and format them."""
        if self._event_bus is None:
            return "## Events\nNo pending events."

        events = self._event_bus.drain()
        if not events:
            return "## Events\nNo pending events."

        lines = [f"## Events ({len(events)} pending)"]
        for ev in events:
            payload_str = ", ".join(f"{k}={v}" for k, v in ev.payload.items())
            lines.append(
                f"- [{ev.priority.name}] {ev.type} from {ev.source}: {payload_str}"
            )
        return "\n".join(lines)

    def _build_orders_section(self) -> str:
        """Format active heartbeat standing orders."""
        if self._standing_order_mgr is None:
            return "## Standing Orders\nNo active standing orders."

        orders = self._standing_order_mgr.get_heartbeat_orders()
        if not orders:
            return "## Standing Orders\nNo active standing orders."

        lines = [f"## Standing Orders ({len(orders)} active)"]
        for o in orders:
            lines.append(
                f"- **{o.name}** (approval={o.approval}): {o.scope}"
            )
        return "\n".join(lines)

    def _create_provider(self):
        """Create LLM provider from config (same logic as AgentManager)."""
        from picoclaw.providers import AnthropicProvider, OpenAIProvider

        if self.config.provider == "openai":
            api_key = self.config.openai_api_key or ""
            return OpenAIProvider(api_key=api_key, model=self.config.model)
        else:
            api_key = self.config.anthropic_api_key or ""
            return AnthropicProvider(api_key=api_key, model=self.config.model)

    def _execute(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            last_output = self._last_output

        try:
            self.command_queue.enqueue(LANE_HEARTBEAT, self._make_heartbeat_task(last_output))
        except Exception:
            with self._lock:
                self._running = False
            logger.exception("HeartbeatService: failed to enqueue heartbeat task")
            raise

    def _make_heartbeat_task(self, last_output: str):
        """Return a callable that runs one heartbeat triage turn and clears _running."""
        def do_heartbeat():
            _last_output = last_output
            try:
                user_instruction = self._build_triage_prompt()

                bootstrap_files = self.bootstrap_loader.load()
                system_parts = []
                for name in ("SOUL.md", "MEMORY.md"):
                    if name in bootstrap_files:
                        system_parts.append(bootstrap_files[name])
                system_prompt = "\n\n".join(system_parts) if system_parts else "You are a helpful assistant."

                if self._provider is None:
                    self._provider = self._create_provider()

                messages = [
                    Message(role="system", content=system_prompt),
                    Message(role="user", content=user_instruction),
                ]
                response = self._provider.chat(messages, tools=[])

                content = (response.content or "").strip()

                if content == "HEARTBEAT_OK":
                    return
                if content == _last_output:
                    return

                _last_output = content

                if self._delivery_queue:
                    output_channel_name = self.gateway._output_channel
                    self._delivery_queue.enqueue(output_channel_name, "system", content)
                else:
                    output_channel = self.gateway.get_channel(self.gateway._output_channel)
                    if output_channel:
                        output_channel.send("system", content)

            except Exception as e:
                logger.error("Heartbeat execution failed: %s", e)
            finally:
                with self._lock:
                    self._running = False
                    self._last_run_at = time.time()
                    self._last_output = _last_output

        return do_heartbeat

    def trigger(self) -> str:
        """Force a heartbeat run, bypassing interval and active hours checks."""
        with self._lock:
            if self._running:
                return "Heartbeat is already running."
            # Mark running immediately so _poll_loop cannot race and enqueue a
            # duplicate before do_trigger is dequeued and begins executing.
            self._running = True
            last_output = self._last_output

        try:
            if self.command_queue:
                self.command_queue.enqueue(LANE_HEARTBEAT, self._make_heartbeat_task(last_output))
            else:
                self._make_heartbeat_task(last_output)()
        except Exception:
            with self._lock:
                self._running = False
            logger.exception("HeartbeatService: failed to trigger heartbeat")
            raise
        return "Heartbeat triggered."

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None:
                return
            self._shutdown.clear()
            self._thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._start_lock:
            self._thread = None

    def _poll_loop(self) -> None:
        while not self._shutdown.is_set():
            ok, reason = self.should_run()
            if ok:
                self._execute()
            self._shutdown.wait(timeout=1)
