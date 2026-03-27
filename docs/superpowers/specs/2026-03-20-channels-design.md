# Channels Design

## Overview

Implement a channel abstraction for PicoClaw, enabling multi-platform support with CLI and Feishu channels. Based on [claw0 s04_channels](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s04_channels.md).

## Requirements

| Aspect | Decision |
|--------|----------|
| Channels | CLI + Feishu |
| Feishu messages | Full multi-type (text, images, files, cards) |
| Feishu connection | Webhook (push) — requires public URL |
| Session isolation | Peer-scoped (each user/group gets own session) |
| Concurrency | Thread per channel with shared queue |

## Architecture

```
                    ┌─────────────┐
    CLI (stdin) ────┤             │
                    │  Channel    │──── InboundMessage ────┐
    Feishu ─────────┤  Manager    │                        │
    (webhook)       └─────────────┘                        ▼
                                                    ┌─────────────┐
                                                    │ Dispatcher  │
                                                    │             │
                                                    │ - session   │
                                                    │   routing   │
                                                    │ - agent     │
                                                    │   turn      │
                                                    └──────┬──────┘
                                                           │
                    ┌─────────────┐                        │
    CLI (stdout) ◄──┤             │◄── response ───────────┘
                    │  Channel    │
    Feishu API ◄────┤  Manager    │
                    └─────────────┘
```

### File Structure

```
picoclaw/
├── channels/
│   ├── __init__.py      # Exports
│   ├── base.py          # Channel ABC, InboundMessage, Media
│   ├── cli.py           # CLIChannel
│   ├── feishu.py        # FeishuChannel (webhook + API)
│   ├── manager.py       # ChannelManager registry
│   └── dispatcher.py    # run_agent_turn, session key building
├── core/
│   └── config.py        # Add Feishu config fields
├── sessions/
│   └── store.py         # Add get_or_create_session
└── cli/
    └── main.py          # Refactor to use channels
```

### Threading Model

```
Main Thread
    │
    ├── CLIChannel thread (blocking input())
    │       │
    │       └──► InboundMessage ──► Queue
    │
    ├── FeishuChannel thread (Flask webhook server)
    │       │
    │       └──► InboundMessage ──► Queue
    │
    └── Dispatcher thread (consumes queue)
            │
            └──► run_agent_turn() ──► channel.send()
```

## Component Designs

### InboundMessage & Media

The universal message format that normalizes all platform inputs:

```python
@dataclass
class Media:
    type: str          # "image", "file", "audio", "video"
    url: str           # Download URL or file path
    name: str = ""     # Filename
    mime_type: str = ""

@dataclass
class InboundMessage:
    text: str
    sender_id: str
    channel: str = ""          # "cli", "feishu"
    account_id: str = ""       # Which bot received it
    peer_id: str = ""          # DM=user_id, group=chat_id
    is_group: bool = False
    media: list[Media] = field(default_factory=list)
    raw: dict = field(default_factory=dict)  # Original payload
```

### peer_id Encoding

| Context | peer_id Format |
|---------|----------------|
| CLI | `cli-user` |
| Feishu DM | `user_id` |
| Feishu group | `chat_id` |

### Channel ABC

```python
class Channel(ABC):
    name: str = "unknown"
    
    @abstractmethod
    def receive(self) -> InboundMessage | None:
        """Block until a message arrives, return None to signal shutdown."""
    
    @abstractmethod
    def send(self, to: str, text: str, **kwargs) -> bool:
        """Send response to peer_id. Returns success."""
    
    def start(self) -> None:
        """Optional: called when channel starts (e.g., start webhook server)."""
    
    def stop(self) -> None:
        """Optional: called on shutdown."""
```

### CLIChannel

```python
class CLIChannel(Channel):
    name = "cli"
    
    def __init__(self, console: Console | None = None):
        self.console = console or Console()
        self._running = True
    
    def receive(self) -> InboundMessage | None:
        if not self._running:
            return None
        
        try:
            text = Prompt.ask("[cyan]You[/cyan]")
            if not text or text.lower() in ("exit", "quit"):
                self._running = False
                return None
            
            return InboundMessage(
                text=text,
                sender_id="cli-user",
                channel="cli",
                account_id="cli-local",
                peer_id="cli-user",
            )
        except (KeyboardInterrupt, EOFError):
            self._running = False
            return None
    
    def send(self, to: str, text: str, **kwargs) -> bool:
        self.console.print(f"[green]Assistant[/green]: {text}\n")
        return True
    
    def stop(self) -> None:
        self._running = False
```

### FeishuChannel

Webhook-based channel for Feishu/Lark integration:

```python
class FeishuChannel(Channel):
    name = "feishu"
    
    def __init__(self, app_id: str, app_secret: str, 
                 webhook_port: int = 8080,
                 verification_token: str | None = None):
        self.app_id = app_id
        self.app_secret = app_secret
        self.webhook_port = webhook_port
        self.verification_token = verification_token
        
        self._access_token: str | None = None
        self._token_expires: float = 0
        self._message_queue: Queue[InboundMessage] = Queue()
        self._server: Flask | None = None
        self._server_thread: Thread | None = None
    
    def start(self) -> None:
        """Start Flask webhook server in background thread."""
        self._server = Flask(__name__)
        self._setup_routes()
        self._server_thread = Thread(target=self._run_server, daemon=True)
        self._server_thread.start()
    
    def receive(self) -> InboundMessage | None:
        """Block on queue, return message when webhook receives one."""
        return self._message_queue.get()
    
    def send(self, to: str, text: str, **kwargs) -> bool:
        """Send message via Feishu API."""
        self._ensure_token()
        # POST to /im/v1/messages
```

#### Webhook Handler

```python
def _handle_webhook(self, data: dict) -> dict:
    # 1. URL verification challenge
    if "challenge" in data:
        return {"challenge": data["challenge"]}
    
    # 2. Event callback
    event = data.get("event", {})
    msg = event.get("message", {})
    
    # 3. Check if bot was mentioned (for group chats)
    mentions = msg.get("mentions", [])
    is_mentioned = any(m.get("id", {}).get("open_id") == self._bot_id for m in mentions)
    
    # 4. Parse message content
    content = self._parse_message_content(msg)
    
    # 5. Build InboundMessage
    inbound = InboundMessage(
        text=content.text,
        sender_id=event.get("sender", {}).get("sender_id", {}).get("open_id", ""),
        channel="feishu",
        account_id=self.app_id,
        peer_id=msg.get("chat_id", ""),
        is_group=msg.get("chat_type") == "group",
        media=content.media,
        raw=data,
    )
    
    self._message_queue.put(inbound)
    return {"code": 0}
```

#### Message Types Supported

| Type | Handling |
|------|----------|
| `text` | Extract text content |
| `image` | Extract image_key, build download URL |
| `file` | Extract file_key, name, build download URL |
| `post` (rich text) | Flatten to plain text |
| `interactive` (card) | Extract card action data |

#### Authentication

```python
def _ensure_token(self) -> None:
    """Refresh access token if expired."""
    if time.time() < self._token_expires - 60:
        return
    
    resp = httpx.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": self.app_id, "app_secret": self.app_secret}
    )
    data = resp.json()
    self._access_token = data["tenant_access_token"]
    self._token_expires = time.time() + data["expire"]
```

### ChannelManager

Registry that holds all active channels:

```python
class ChannelManager:
    def __init__(self):
        self._channels: dict[str, Channel] = {}
        self._message_queue: Queue[InboundMessage] = Queue()
        self._threads: list[Thread] = []
        self._running = False
    
    def register(self, channel: Channel) -> None:
        """Register a channel."""
        self._channels[channel.name] = channel
    
    def get(self, name: str) -> Channel | None:
        """Get channel by name."""
        return self._channels.get(name)
    
    def start_all(self) -> None:
        """Start all channels in separate threads."""
        self._running = True
        for channel in self._channels.values():
            channel.start()
            thread = Thread(target=self._channel_loop, args=(channel,), daemon=True)
            thread.start()
            self._threads.append(thread)
    
    def _channel_loop(self, channel: Channel) -> None:
        """Receive loop for a single channel."""
        while self._running:
            msg = channel.receive()
            if msg is None:
                break
            self._message_queue.put(msg)
    
    def receive(self) -> InboundMessage | None:
        """Get next message from any channel (blocks)."""
        try:
            return self._message_queue.get(timeout=1.0)
        except Empty:
            return None
    
    def stop_all(self) -> None:
        """Stop all channels."""
        self._running = False
        for channel in self._channels.values():
            channel.stop()
```

### Dispatcher

Routes messages to agent and handles responses:

```python
def build_session_key(channel: str, account_id: str, peer_id: str) -> str:
    """Build unique session key for peer-scoped sessions."""
    return f"{channel}:{account_id}:{peer_id}"

def run_agent_turn(
    inbound: InboundMessage,
    manager: ChannelManager,
    store: SessionStore,
    agent_factory: Callable[[], AgentLoop],
    command_handler_factory: Callable[[list[Message]], CommandHandler],
) -> None:
    """Process one inbound message through the agent."""
    
    # 1. Get or create session for this peer
    session_key = build_session_key(inbound.channel, inbound.account_id, inbound.peer_id)
    session_id = store.get_or_create_session(session_key)
    
    # 2. Load session messages
    messages = store.load_session(session_id)
    
    # 3. Check for commands first
    commands = command_handler_factory(messages)
    result = commands.parse(inbound.text)
    if result.handled:
        if result.output:
            channel = manager.get(inbound.channel)
            if channel:
                channel.send(inbound.peer_id, result.output)
        return
    
    # 4. Run agent
    agent = agent_factory()
    agent.messages = messages
    response = agent.run(inbound.text)
    
    # 5. Save and respond
    store.save_turn(agent.messages)
    
    channel = manager.get(inbound.channel)
    if channel:
        channel.send(inbound.peer_id, response)
```

## Integration

### Config Changes

```python
@dataclass
class Config:
    # ... existing fields ...
    
    # Feishu
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_webhook_port: int = 8080
    feishu_verification_token: str | None = None
    
    # Channels
    enabled_channels: list[str] = field(default_factory=lambda: ["cli"])
    
    def _load_from_env(self) -> None:
        # ... existing ...
        if app_id := os.getenv("FEISHU_APP_ID"):
            self.feishu_app_id = app_id
        if app_secret := os.getenv("FEISHU_APP_SECRET"):
            self.feishu_app_secret = app_secret
        if port := os.getenv("FEISHU_WEBHOOK_PORT"):
            self.feishu_webhook_port = int(port)
        if token := os.getenv("FEISHU_VERIFICATION_TOKEN"):
            self.feishu_verification_token = token
        if channels := os.getenv("PICOCLAW_CHANNELS"):
            self.enabled_channels = [c.strip() for c in channels.split(",")]
```

### SessionStore Changes

```python
class SessionStore:
    # ... existing methods ...
    
    def get_or_create_session(self, session_key: str) -> str:
        """Get existing session by key or create new one.
        
        Used for peer-scoped sessions where session_key is like:
        'feishu:app_id:chat_id' or 'cli:cli-local:cli-user'
        """
        for sid, info in self._index["sessions"].items():
            if info["name"] == session_key:
                return sid
        
        return self.create_session(session_key)
```

### CLI Entry Point

```python
def main() -> int:
    config = Config.load()
    console = Console()
    
    # Initialize core components
    provider = create_provider(config)
    sessions_dir = Path(config.sessions_dir or ".picoclaw/sessions")
    store = SessionStore(sessions_dir)
    token_counter = TokenCounter(config.provider, config.model)
    guard = ContextGuard(token_counter, provider)
    
    # Setup tools
    discover_tools(plugins_dir=config.plugins_dir)
    tools = get_all_tools()
    
    # Factory functions for dispatcher
    def agent_factory():
        agent = AgentLoop(config, provider)
        for t in tools:
            agent.register_tool(t)
        return agent
    
    def command_handler_factory(messages):
        return CommandHandler(store, guard, messages)
    
    # Setup channels
    manager = ChannelManager()
    
    if "cli" in config.enabled_channels:
        manager.register(CLIChannel(console))
    
    if "feishu" in config.enabled_channels:
        if not config.feishu_app_id or not config.feishu_app_secret:
            console.print("[red]Error: FEISHU_APP_ID and FEISHU_APP_SECRET required[/red]")
            return 1
        manager.register(FeishuChannel(
            app_id=config.feishu_app_id,
            app_secret=config.feishu_app_secret,
            webhook_port=config.feishu_webhook_port,
        ))
    
    console.print(f"[bold]PicoClaw v0.1.0[/bold] | Channels: {', '.join(config.enabled_channels)}")
    
    # Start channels and dispatch loop
    manager.start_all()
    
    try:
        while True:
            msg = manager.receive()
            if msg is None:
                continue
            run_agent_turn(msg, manager, store, agent_factory, command_handler_factory)
    except KeyboardInterrupt:
        console.print("\n[dim]Bye![/dim]")
    finally:
        manager.stop_all()
    
    return 0
```

### Environment Variables

```bash
# .env
FEISHU_APP_ID=cli_xxxxx
FEISHU_APP_SECRET=xxxxx
FEISHU_WEBHOOK_PORT=8080
FEISHU_VERIFICATION_TOKEN=xxxxx  # Optional
PICOCLAW_CHANNELS=cli,feishu     # Enable both
```

### Dependencies

Add to `pyproject.toml`:
```toml
dependencies = [
    # ... existing ...
    "flask>=3.0.0",  # For Feishu webhook server
]
```

## Error Handling

| Scenario | Handling |
|----------|----------|
| Feishu webhook verification fails | Return 401, log warning |
| Feishu API token refresh fails | Retry once, then log error, skip message |
| Feishu send fails | Log error, don't crash |
| Channel thread crashes | Log error, remove from manager |
| Agent error | Send error message back to user via channel |

### Graceful Shutdown

```python
def main():
    # ... setup ...
    
    def signal_handler(sig, frame):
        console.print("\n[dim]Shutting down...[/dim]")
        manager.stop_all()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
```

## Testing Strategy

### Test Files

```
tests/
├── test_channel_base.py       # InboundMessage, Channel ABC
├── test_cli_channel.py        # CLIChannel with mocked input
├── test_feishu_channel.py     # FeishuChannel webhook parsing, API calls
├── test_channel_manager.py    # Registration, threading, queue
├── test_dispatcher.py         # Session routing, agent turn
└── test_channel_integration.py # End-to-end flow
```

### Test Focus

| Component | Test Focus | Count |
|-----------|------------|-------|
| `InboundMessage` | Dataclass creation, peer_id formats | ~3 |
| `CLIChannel` | receive/send with mocked I/O | ~4 |
| `FeishuChannel` | Webhook parsing, token refresh, message types | ~8 |
| `ChannelManager` | Register, start/stop, queue routing | ~5 |
| `Dispatcher` | Session key building, agent turn flow | ~4 |
| **Integration** | Full flow: message → agent → response | ~3 |

### Mocking Strategy

- **CLIChannel**: Mock `Prompt.ask` and `Console.print`
- **FeishuChannel**: Mock `httpx` for API calls, use Flask test client for webhook
- **Agent**: Mock `LLMProvider.chat` to return canned responses

## Success Criteria

1. CLI channel works as before (backward compatible)
2. Feishu webhook receives and parses all message types
3. Feishu API sends responses correctly
4. Peer-scoped sessions isolate conversations
5. Multiple channels can run concurrently
6. Graceful shutdown works
7. All tests pass
