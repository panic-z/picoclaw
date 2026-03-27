from threading import Event, Thread, Lock
from typing import TYPE_CHECKING, Callable

from rich.console import Console

from picoclaw.channels.base import Channel, InboundMessage

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway


class CLIChannel(Channel):
    """CLI channel that connects through the Gateway."""

    name = "cli"
    max_message_length = 0  # unlimited

    def __init__(self, console: Console | None = None):
        self.console = console or Console()
        self._start_lock = Lock()
        self._console_lock = Lock()  # Lock for console output
        self._running = False
        self._gateway: "Gateway | None" = None
        self._response_received = Event()
        self._response_received.set()
        self._thread: Thread | None = None
        self._input_active = False  # Flag to suppress background output during input
        self._pending_background_messages: list[str] = []  # Queue background messages

    def set_gateway(self, gateway: "Gateway") -> None:
        """Set the gateway this channel connects through."""
        self._gateway = gateway

    def start(self) -> None:
        """Start the CLI input loop in a background thread."""
        with self._start_lock:
            if self._running:
                return
            self._running = True
            self._thread = Thread(target=self._input_loop, daemon=True)
            self._thread.start()

    def _input_loop(self) -> None:
        """Read input and submit to gateway."""
        while self._running:
            # Wait for previous response before prompting
            self._response_received.wait()
            self._response_received.clear()

            try:
                # Mark input as active to suppress background messages
                import sys
                with self._console_lock:
                    self._input_active = True
                    # Print prompt inside the lock
                    sys.stdout.write("\033[36mYou:\033[0m ")
                    sys.stdout.flush()
                
                # Input is NOT under lock - it needs to block
                text = input()  # Plain input without prompt argument
                
                # Mark input as inactive and flush any pending background messages
                import sys
                with self._console_lock:
                    self._input_active = False
                    if self._pending_background_messages:
                        for msg in self._pending_background_messages:
                            print(msg, end='')  # Use plain print, not Rich
                        sys.stdout.flush()
                        self._pending_background_messages.clear()
                
                # Only exit on explicit "exit" or "quit" commands, not empty input
                if text and text.lower() in ("exit", "quit"):
                    self._running = False
                    self._response_received.set()
                    break
                
                # Skip empty input - just show prompt again
                if not text:
                    self._response_received.set()
                    continue

                message = InboundMessage(
                    text=text,
                    sender_id="cli-user",
                    channel="cli",
                    account_id="cli-local",
                    peer_id="cli-user",
                )

                if self._gateway:
                    # Submit and wait for response
                    future = self._gateway.submit(message)
                    try:
                        response = future.result(timeout=120)  # Wait up to 2 minutes
                        if response:
                            with self._console_lock:
                                # Use plain print with ANSI codes - don't mix Rich with input()
                                import sys
                                print(f"\033[32mAssistant:\033[0m {response}")
                                print()  # Extra blank line for spacing
                                sys.stdout.flush()
                        self._response_received.set()
                    except Exception as e:
                        with self._console_lock:
                            import sys
                            print(f"\033[31mError:\033[0m {e}\n")
                            sys.stdout.flush()
                        self._response_received.set()
                else:
                    with self._console_lock:
                        import sys
                        print("\033[31mGateway not connected\033[0m")
                        sys.stdout.flush()
                    self._response_received.set()

            except (KeyboardInterrupt, EOFError):
                self._running = False
                self._response_received.set()
                break

    def receive(self) -> InboundMessage | None:
        """Legacy method - not used when connected through Gateway."""
        return None

    def send(self, to: str, text: str, **kwargs) -> bool:
        """Send response to CLI (used by background services like heartbeat/cron)."""
        if to == "system":
            # Background output - queue if input is active, otherwise print immediately
            import sys
            with self._console_lock:
                msg = f"\n\033[2m[system]\033[0m {text}\n"  # ANSI dim style
                if self._input_active:
                    # Queue it for later
                    self._pending_background_messages.append(msg)
                else:
                    # Print immediately with plain print
                    print(msg, end='')
                    sys.stdout.flush()
            # Don't set event - don't interrupt user input
            return True

        # User responses are handled directly in _input_loop via the Future,
        # so ignore delivery-queue duplicates to avoid double-printing.
        return True

    def stop(self) -> None:
        """Stop the CLI channel."""
        with self._start_lock:
            self._running = False
            self._response_received.set()
            self._thread = None
