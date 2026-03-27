# Gateway & Routing Design

## Overview

Implement multi-agent routing with a 5-tier BindingTable and WebSocket Gateway for PicoClaw. Based on [claw0 s05_gateway_routing](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s05_gateway_routing.md).

## Requirements

| Aspect | Decision |
|--------|----------|
| Multi-agent | Yes — each agent has own personality, model, dm_scope |
| Routing | 5-tier BindingTable (peer → guild → account → channel → default) |
| Gateway | WebSocket server with JSON-RPC 2.0 |
| Config storage | YAML files (agents.yaml, bindings.yaml) |
| Per-agent models | Yes — agents can specify different provider/model |

## Architecture

```
                         ┌─────────────────┐
    CLI Channel ─────────┤                 │
                         │  ChannelManager │──► InboundMessage
    Feishu Channel ──────┤                 │         │
                         └─────────────────┘         │
                                                     ▼
                         ┌─────────────────┐   ┌───────────┐
    WebSocket Gateway ───┤  GatewayServer  │──►│  Router   │
    (JSON-RPC 2.0)       └─────────────────┘   │           │
                                               │ ┌───────┐ │
                                               │ │Binding│ │
                                               │ │ Table │ │
                                               │ └───────┘ │
                                               └─────┬─────┘
                                                     │
                                              (agent_id, binding)
                                                     │
                                                     ▼
                                            ┌──────────────┐
                                            │ AgentManager │
                                            │              │
                                            │ ┌──────────┐ │
                                            │ │AgentConfig│ │
                                            │ │  (YAML)  │ │
                                            │ └──────────┘ │
                                            └──────┬───────┘
                                                   │
                                                   ▼
                                            ┌──────────────┐
                                            │  AgentLoop   │
                                            │ (per-agent   │
                                            │  provider)   │
                                            └──────────────┘
```

### File Structure

```
picoclaw/
├── routing/
│   ├── __init__.py
│   ├── binding.py      # Binding, BindingTable
│   ├── router.py       # Router (replaces dispatcher)
│   └── loader.py       # Load YAML configs
├── agents/
│   ├── __init__.py
│   ├── config.py       # AgentConfig dataclass
│   └── manager.py      # AgentManager registry
├── gateway/
│   ├── __init__.py
│   └── server.py       # GatewayServer (WebSocket + JSON-RPC)
├── .picoclaw/
│   ├── agents.yaml     # Agent definitions
│   └── bindings.yaml   # Route bindings
```

## Component Designs

### AgentConfig

```python
@dataclass
class AgentConfig:
    id: str                          # "luna", "sage"
    name: str                        # Display name
    personality: str = ""            # "friendly and helpful"
    provider: str = ""               # "anthropic", "openai" (empty = use global)
    model: str = ""                  # "gpt-4", "claude-3" (empty = use global)
    dm_scope: str = "per-peer"       # Session isolation level
    tools: list[str] | None = None   # Tool whitelist (None = all tools)

    def system_prompt(self) -> str:
        parts = [f"You are {self.name}."]
        if self.personality:
            parts.append(self.personality)
        return " ".join(parts)
```

### agents.yaml Example

```yaml
agents:
  - id: luna
    name: Luna
    personality: "You are friendly, curious, and love helping with creative tasks."
    dm_scope: per-peer

  - id: sage
    name: Sage
    personality: "You are precise, technical, and excel at coding tasks."
    provider: anthropic
    model: claude-sonnet-4-20250514
    dm_scope: per-channel-peer

  - id: default
    name: Assistant
    personality: "You are a helpful assistant."
    dm_scope: per-peer
```

### dm_scope Options

| Value | Session Key Format | Use Case |
|-------|-------------------|----------|
| `main` | `agent:{id}:main` | Shared session for all users |
| `per-peer` | `agent:{id}:direct:{peer}` | Each user isolated (default) |
| `per-channel-peer` | `agent:{id}:{channel}:direct:{peer}` | Per platform per user |
| `per-account-channel-peer` | `agent:{id}:{channel}:{account}:direct:{peer}` | Most isolated |

### Binding & BindingTable

```python
@dataclass
class Binding:
    agent_id: str        # "luna", "sage"
    tier: int            # 1-5 (lower = more specific)
    match_key: str       # "peer_id" | "guild_id" | "account_id" | "channel" | "default"
    match_value: str     # e.g., "feishu:user123", "cli", "*"
    priority: int = 0    # Within same tier, higher = preferred
```

### 5-Tier Resolution

| Tier | match_key | Example match_value | Effect |
|------|-----------|---------------------|--------|
| 1 | `peer_id` | `feishu:user123` | Specific user gets this agent |
| 2 | `guild_id` | `group-abc` | All users in a group |
| 3 | `account_id` | `bot-001` | All messages to this bot account |
| 4 | `channel` | `feishu` | All Feishu users |
| 5 | `default` | `*` | Fallback |

### bindings.yaml Example

```yaml
bindings:
  - agent_id: sage
    tier: 1
    match_key: peer_id
    match_value: "feishu:admin-001"
    priority: 10

  - agent_id: luna
    tier: 4
    match_key: channel
    match_value: feishu

  - agent_id: default
    tier: 5
    match_key: default
    match_value: "*"
```

### BindingTable.resolve()

```python
class BindingTable:
    def __init__(self):
        self._bindings: list[Binding] = []

    def add(self, binding: Binding) -> None:
        self._bindings.append(binding)
        self._bindings.sort(key=lambda b: (b.tier, -b.priority))

    def resolve(self, channel: str, account_id: str, 
                guild_id: str, peer_id: str) -> tuple[str | None, Binding | None]:
        for b in self._bindings:
            if self._matches(b, channel, account_id, guild_id, peer_id):
                return b.agent_id, b
        return None, None

    def _matches(self, b: Binding, channel: str, account_id: str,
                 guild_id: str, peer_id: str) -> bool:
        if b.tier == 1 and b.match_key == "peer_id":
            if ":" in b.match_value:
                return b.match_value == f"{channel}:{peer_id}"
            return b.match_value == peer_id
        if b.tier == 2 and b.match_key == "guild_id":
            return b.match_value == guild_id
        if b.tier == 3 and b.match_key == "account_id":
            return b.match_value == account_id
        if b.tier == 4 and b.match_key == "channel":
            return b.match_value == channel
        if b.tier == 5 and b.match_key == "default":
            return True
        return False
```

### AgentManager

```python
class AgentManager:
    def __init__(self, global_config: Config):
        self._global_config = global_config
        self._agents: dict[str, AgentConfig] = {}
        self._providers: dict[str, LLMProvider] = {}

    def load_from_yaml(self, path: Path) -> None:
        """Load agent configs from YAML file."""

    def get_config(self, agent_id: str) -> AgentConfig | None:
        return self._agents.get(agent_id)

    def create_agent_loop(self, agent_id: str, tools: list[Tool]) -> AgentLoop:
        config = self._agents[agent_id]
        provider = self._get_or_create_provider(config)
        
        loop = AgentLoop(self._global_config, provider)
        loop.messages = [Message(role="system", content=config.system_prompt())]
        for tool in tools:
            loop.register_tool(tool)
        return loop

    def _get_or_create_provider(self, config: AgentConfig) -> LLMProvider:
        provider_name = config.provider or self._global_config.provider
        model = config.model or self._global_config.model
        cache_key = f"{provider_name}:{model}"
        
        if cache_key not in self._providers:
            self._providers[cache_key] = create_provider(provider_name, model, self._global_config)
        return self._providers[cache_key]
```

### Router

```python
class Router:
    def __init__(
        self,
        binding_table: BindingTable,
        agent_manager: AgentManager,
        store: SessionStore,
        tools: list[Tool],
        command_handler_factory: Callable,
    ):
        self._binding_table = binding_table
        self._agent_manager = agent_manager
        self._store = store
        self._tools = tools
        self._command_handler_factory = command_handler_factory

    def route(self, inbound: InboundMessage) -> str:
        # 1. Resolve agent
        agent_id, _ = self._binding_table.resolve(
            channel=inbound.channel,
            account_id=inbound.account_id,
            guild_id=inbound.raw.get("guild_id", ""),
            peer_id=inbound.peer_id,
        )
        agent_id = agent_id or "default"
        
        # 2. Build session key with dm_scope
        agent_config = self._agent_manager.get_config(agent_id)
        session_key = build_session_key(
            agent_id=agent_id,
            channel=inbound.channel,
            account_id=inbound.account_id,
            peer_id=inbound.peer_id,
            dm_scope=agent_config.dm_scope,
        )
        
        # 3. Load session
        session_id = self._store.get_or_create_session(session_key)
        messages = self._store.load_session(session_id)
        
        # 4. Check commands
        commands = self._command_handler_factory(messages)
        result = commands.parse(inbound.text)
        if result.handled:
            return result.output or ""
        
        # 5. Run agent
        agent = self._agent_manager.create_agent_loop(agent_id, self._tools)
        if messages:
            agent.messages = messages
        response = agent.run(inbound.text)
        
        # 6. Save and return
        self._store.save_turn(agent.messages)
        return response
```

### build_session_key (Updated)

```python
def build_session_key(
    agent_id: str,
    channel: str,
    account_id: str,
    peer_id: str,
    dm_scope: str = "per-peer",
) -> str:
    if dm_scope == "main":
        return f"agent:{agent_id}:main"
    if dm_scope == "per-peer":
        return f"agent:{agent_id}:direct:{peer_id}"
    if dm_scope == "per-channel-peer":
        return f"agent:{agent_id}:{channel}:direct:{peer_id}"
    if dm_scope == "per-account-channel-peer":
        return f"agent:{agent_id}:{channel}:{account_id}:direct:{peer_id}"
    return f"agent:{agent_id}:direct:{peer_id}"
```

### GatewayServer

```python
class GatewayServer:
    def __init__(self, router: Router, host: str = "0.0.0.0", port: int = 8765):
        self._router = router
        self._host = host
        self._port = port

    async def start(self) -> None:
        self._server = await websockets.serve(
            self._handle_connection, self._host, self._port
        )

    async def _handle_connection(self, websocket):
        async for message in websocket:
            response = await self._handle_message(message)
            await websocket.send(response)

    async def _handle_message(self, raw: str) -> str:
        req = json.loads(raw)
        if req.get("method") == "chat":
            params = req.get("params", {})
            inbound = InboundMessage(
                text=params.get("text", ""),
                sender_id=params.get("peer_id", "anonymous"),
                channel="gateway",
                account_id=params.get("account_id", "gateway"),
                peer_id=params.get("peer_id", "anonymous"),
            )
            result = self._router.route(inbound)
            return json.dumps({"jsonrpc": "2.0", "result": result, "id": req.get("id")})
        # ... error handling
```

### JSON-RPC Methods

| Method | Params | Description |
|--------|--------|-------------|
| `chat` | `text`, `peer_id`, `channel?`, `account_id?` | Send message, get response |
| `bindings` | — | List all route bindings |
| `agents` | — | List all agents |

## Integration

### Config Changes

```python
@dataclass
class Config:
    # ... existing fields ...
    
    # Gateway
    gateway_enabled: bool = False
    gateway_port: int = 8765
    
    # Routing
    agents_file: str = ".picoclaw/agents.yaml"
    bindings_file: str = ".picoclaw/bindings.yaml"
```

### New CLI Commands

| Command | Description |
|---------|-------------|
| `/agents` | List all configured agents |
| `/bindings` | List all route bindings |
| `/route <channel> <peer>` | Test which agent would handle a message |
| `/switch <agent>` | Force current session to use specific agent |
| `/gateway` | Start WebSocket gateway |

### Dependencies

Add to `pyproject.toml`:
```toml
"websockets>=12.0",
"pyyaml>=6.0",
```

## Testing Strategy

### Test Files

```
tests/
├── test_agent_config.py
├── test_agent_manager.py
├── test_binding.py
├── test_binding_table.py
├── test_router.py
├── test_gateway_server.py
└── test_routing_integration.py
```

### Test Focus

| Component | Tests | Focus |
|-----------|-------|-------|
| `AgentConfig` | ~4 | Dataclass, system_prompt, defaults |
| `AgentManager` | ~6 | YAML loading, provider caching |
| `BindingTable` | ~8 | All 5 tiers, priority, first-match |
| `Router` | ~5 | Routing flow, dm_scope keys |
| `GatewayServer` | ~5 | JSON-RPC parsing, errors |
| **Integration** | ~4 | Full message → agent → response |

## Success Criteria

1. Multi-agent routing works with 5-tier BindingTable
2. Each agent can have different provider/model
3. dm_scope correctly isolates sessions
4. WebSocket Gateway accepts JSON-RPC 2.0
5. YAML configs load correctly
6. Backward compatible (works without agents.yaml)
7. All tests pass
