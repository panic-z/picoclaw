# Gateway & Routing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add multi-agent routing with 5-tier BindingTable and WebSocket Gateway.

**Architecture:** Layered design with BindingTable for routing resolution, AgentManager for agent lifecycle, Router as the central dispatcher, and GatewayServer for WebSocket access.

**Tech Stack:** Python 3.11+, websockets, PyYAML, existing picoclaw infrastructure

---

## File Structure

```
picoclaw/
├── routing/
│   ├── __init__.py      # Exports
│   ├── binding.py       # Binding, BindingTable
│   ├── router.py        # Router
│   └── session_key.py   # build_session_key with dm_scope
├── agents/
│   ├── __init__.py      # Exports
│   ├── config.py        # AgentConfig dataclass
│   └── manager.py       # AgentManager
├── gateway/
│   ├── __init__.py      # Exports
│   └── server.py        # GatewayServer
├── core/config.py       # Add gateway/routing fields
├── sessions/commands.py # Add /agents, /bindings, /route commands
└── cli/main.py          # Integrate Router
```

---

## Task 1: Add Dependencies

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add websockets and pyyaml**

```toml
dependencies = [
    "anthropic>=0.30.0",
    "openai>=1.30.0",
    "rich>=13.0.0",
    "python-dotenv>=1.0.0",
    "pydantic>=2.0.0",
    "httpx>=0.27.0",
    "tiktoken>=0.7.0",
    "flask>=3.0.0",
    "websockets>=12.0",
    "pyyaml>=6.0",
]
```

- [ ] **Step 2: Install dependencies**

Run: `pip install -e .`
Expected: websockets and pyyaml installed

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "deps: add websockets and pyyaml for gateway/routing"
```

---

## Task 2: AgentConfig Dataclass

**Files:**
- Create: `picoclaw/agents/__init__.py`
- Create: `picoclaw/agents/config.py`
- Create: `tests/test_agent_config.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_agent_config.py
import pytest
from picoclaw.agents.config import AgentConfig


def test_agent_config_required_fields():
    config = AgentConfig(id="luna", name="Luna")
    assert config.id == "luna"
    assert config.name == "Luna"
    assert config.personality == ""
    assert config.provider == ""
    assert config.model == ""
    assert config.dm_scope == "per-peer"


def test_agent_config_system_prompt_basic():
    config = AgentConfig(id="luna", name="Luna")
    prompt = config.system_prompt()
    assert "You are Luna." in prompt


def test_agent_config_system_prompt_with_personality():
    config = AgentConfig(
        id="sage",
        name="Sage",
        personality="You are precise and technical."
    )
    prompt = config.system_prompt()
    assert "You are Sage." in prompt
    assert "precise and technical" in prompt


def test_agent_config_all_fields():
    config = AgentConfig(
        id="sage",
        name="Sage",
        personality="Technical expert",
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        dm_scope="per-channel-peer",
        tools=["shell", "files"],
    )
    assert config.provider == "anthropic"
    assert config.dm_scope == "per-channel-peer"
    assert config.tools == ["shell", "files"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_agent_config.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Create agents package and AgentConfig**

```python
# picoclaw/agents/__init__.py
from picoclaw.agents.config import AgentConfig

__all__ = ["AgentConfig"]
```

```python
# picoclaw/agents/config.py
from dataclasses import dataclass, field


@dataclass
class AgentConfig:
    id: str
    name: str
    personality: str = ""
    provider: str = ""
    model: str = ""
    dm_scope: str = "per-peer"
    tools: list[str] | None = None

    def system_prompt(self) -> str:
        parts = [f"You are {self.name}."]
        if self.personality:
            parts.append(self.personality)
        return " ".join(parts)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_agent_config.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/agents/ tests/test_agent_config.py
git commit -m "feat(agents): add AgentConfig dataclass"
```

---

## Task 3: Binding & BindingTable

**Files:**
- Create: `picoclaw/routing/__init__.py`
- Create: `picoclaw/routing/binding.py`
- Create: `tests/test_binding_table.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_binding_table.py
import pytest
from picoclaw.routing.binding import Binding, BindingTable


def test_binding_creation():
    b = Binding(agent_id="luna", tier=5, match_key="default", match_value="*")
    assert b.agent_id == "luna"
    assert b.tier == 5
    assert b.priority == 0


def test_binding_table_add_and_sort():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=1, match_key="peer_id", match_value="vip"))
    
    # Should be sorted by tier (ascending)
    assert table._bindings[0].tier == 1
    assert table._bindings[1].tier == 5


def test_binding_table_tier5_default():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    
    agent_id, binding = table.resolve(channel="cli", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "luna"


def test_binding_table_tier4_channel():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "sage"
    
    agent_id, _ = table.resolve(channel="cli", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "luna"


def test_binding_table_tier1_peer_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=1, match_key="peer_id", match_value="feishu:vip-user"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="vip-user")
    assert agent_id == "sage"
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="normal-user")
    assert agent_id == "luna"


def test_binding_table_tier3_account_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=3, match_key="account_id", match_value="bot-001"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="bot-001", guild_id="", peer_id="user1")
    assert agent_id == "sage"


def test_binding_table_tier2_guild_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=2, match_key="guild_id", match_value="group-abc"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="group-abc", peer_id="user1")
    assert agent_id == "sage"


def test_binding_table_priority_within_tier():
    table = BindingTable()
    table.add(Binding("luna", tier=4, match_key="channel", match_value="feishu", priority=0))
    table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu", priority=10))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "sage"  # Higher priority wins
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_binding_table.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement Binding and BindingTable**

```python
# picoclaw/routing/__init__.py
from picoclaw.routing.binding import Binding, BindingTable

__all__ = ["Binding", "BindingTable"]
```

```python
# picoclaw/routing/binding.py
from dataclasses import dataclass


@dataclass
class Binding:
    agent_id: str
    tier: int
    match_key: str
    match_value: str
    priority: int = 0


class BindingTable:
    def __init__(self):
        self._bindings: list[Binding] = []

    def add(self, binding: Binding) -> None:
        self._bindings.append(binding)
        self._bindings.sort(key=lambda b: (b.tier, -b.priority))

    def resolve(
        self, channel: str, account_id: str, guild_id: str, peer_id: str
    ) -> tuple[str | None, Binding | None]:
        for b in self._bindings:
            if self._matches(b, channel, account_id, guild_id, peer_id):
                return b.agent_id, b
        return None, None

    def _matches(
        self, b: Binding, channel: str, account_id: str, guild_id: str, peer_id: str
    ) -> bool:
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

    def list_bindings(self) -> list[Binding]:
        return list(self._bindings)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_binding_table.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/routing/ tests/test_binding_table.py
git commit -m "feat(routing): add Binding and BindingTable with 5-tier resolution"
```

---

## Task 4: build_session_key with dm_scope

**Files:**
- Create: `picoclaw/routing/session_key.py`
- Modify: `picoclaw/routing/__init__.py`
- Create: `tests/test_session_key.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_session_key.py
import pytest
from picoclaw.routing.session_key import build_session_key


def test_session_key_main():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local",
        peer_id="user1", dm_scope="main"
    )
    assert key == "agent:luna:main"


def test_session_key_per_peer():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local",
        peer_id="user1", dm_scope="per-peer"
    )
    assert key == "agent:luna:direct:user1"


def test_session_key_per_channel_peer():
    key = build_session_key(
        agent_id="sage", channel="feishu", account_id="bot-001",
        peer_id="user1", dm_scope="per-channel-peer"
    )
    assert key == "agent:sage:feishu:direct:user1"


def test_session_key_per_account_channel_peer():
    key = build_session_key(
        agent_id="sage", channel="feishu", account_id="bot-001",
        peer_id="user1", dm_scope="per-account-channel-peer"
    )
    assert key == "agent:sage:feishu:bot-001:direct:user1"


def test_session_key_default_scope():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local", peer_id="user1"
    )
    assert key == "agent:luna:direct:user1"  # Default is per-peer
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_session_key.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement build_session_key**

```python
# picoclaw/routing/session_key.py
def build_session_key(
    agent_id: str,
    channel: str,
    account_id: str,
    peer_id: str,
    dm_scope: str = "per-peer",
) -> str:
    """Build session key based on dm_scope."""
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

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/routing/__init__.py
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.routing.session_key import build_session_key

__all__ = ["Binding", "BindingTable", "build_session_key"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_session_key.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/routing/session_key.py picoclaw/routing/__init__.py tests/test_session_key.py
git commit -m "feat(routing): add build_session_key with dm_scope support"
```

---

## Task 5: AgentManager

**Files:**
- Create: `picoclaw/agents/manager.py`
- Modify: `picoclaw/agents/__init__.py`
- Create: `tests/test_agent_manager.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_agent_manager.py
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from picoclaw.agents.manager import AgentManager
from picoclaw.agents.config import AgentConfig
from picoclaw.core.config import Config


@pytest.fixture
def global_config():
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    return config


def test_agent_manager_default_agent(global_config):
    manager = AgentManager(global_config)
    config = manager.get_config("default")
    assert config is not None
    assert config.id == "default"


def test_agent_manager_add_agent(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna"))
    
    config = manager.get_config("luna")
    assert config is not None
    assert config.name == "Luna"


def test_agent_manager_list_agents(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna"))
    manager.add_agent(AgentConfig(id="sage", name="Sage"))
    
    agents = manager.list_agents()
    ids = [a.id for a in agents]
    assert "default" in ids
    assert "luna" in ids
    assert "sage" in ids


def test_agent_manager_load_from_yaml(global_config, tmp_path):
    yaml_content = """
agents:
  - id: luna
    name: Luna
    personality: Friendly helper
  - id: sage
    name: Sage
    provider: anthropic
    model: claude-sonnet-4-20250514
"""
    yaml_file = tmp_path / "agents.yaml"
    yaml_file.write_text(yaml_content)
    
    manager = AgentManager(global_config)
    manager.load_from_yaml(yaml_file)
    
    luna = manager.get_config("luna")
    assert luna.name == "Luna"
    assert luna.personality == "Friendly helper"
    
    sage = manager.get_config("sage")
    assert sage.provider == "anthropic"


def test_agent_manager_get_unknown_returns_none(global_config):
    manager = AgentManager(global_config)
    config = manager.get_config("nonexistent")
    assert config is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_agent_manager.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement AgentManager**

```python
# picoclaw/agents/manager.py
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from picoclaw.agents.config import AgentConfig

if TYPE_CHECKING:
    from picoclaw.core.config import Config


class AgentManager:
    def __init__(self, global_config: "Config"):
        self._global_config = global_config
        self._agents: dict[str, AgentConfig] = {}
        self._ensure_default_agent()

    def _ensure_default_agent(self) -> None:
        if "default" not in self._agents:
            self._agents["default"] = AgentConfig(
                id="default",
                name="Assistant",
                personality=self._global_config.system_prompt,
            )

    def add_agent(self, config: AgentConfig) -> None:
        self._agents[config.id] = config

    def get_config(self, agent_id: str) -> AgentConfig | None:
        return self._agents.get(agent_id)

    def list_agents(self) -> list[AgentConfig]:
        return list(self._agents.values())

    def load_from_yaml(self, path: Path) -> None:
        if not path.exists():
            return
        
        with open(path) as f:
            data = yaml.safe_load(f)
        
        for agent_data in data.get("agents", []):
            config = AgentConfig(
                id=agent_data["id"],
                name=agent_data["name"],
                personality=agent_data.get("personality", ""),
                provider=agent_data.get("provider", ""),
                model=agent_data.get("model", ""),
                dm_scope=agent_data.get("dm_scope", "per-peer"),
                tools=agent_data.get("tools"),
            )
            self._agents[config.id] = config
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/agents/__init__.py
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager

__all__ = ["AgentConfig", "AgentManager"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_agent_manager.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/agents/manager.py picoclaw/agents/__init__.py tests/test_agent_manager.py
git commit -m "feat(agents): add AgentManager with YAML loading"
```

---

## Task 6: YAML Loader for Bindings

**Files:**
- Create: `picoclaw/routing/loader.py`
- Modify: `picoclaw/routing/__init__.py`
- Create: `tests/test_routing_loader.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_routing_loader.py
import pytest
from pathlib import Path
from picoclaw.routing.loader import load_bindings_from_yaml
from picoclaw.routing.binding import BindingTable


def test_load_bindings_from_yaml(tmp_path):
    yaml_content = """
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
"""
    yaml_file = tmp_path / "bindings.yaml"
    yaml_file.write_text(yaml_content)
    
    table = load_bindings_from_yaml(yaml_file)
    
    assert len(table.list_bindings()) == 3
    
    # Test resolution
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="admin-001")
    assert agent_id == "sage"


def test_load_bindings_missing_file(tmp_path):
    table = load_bindings_from_yaml(tmp_path / "nonexistent.yaml")
    assert len(table.list_bindings()) == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_routing_loader.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement loader**

```python
# picoclaw/routing/loader.py
from pathlib import Path

import yaml

from picoclaw.routing.binding import Binding, BindingTable


def load_bindings_from_yaml(path: Path) -> BindingTable:
    table = BindingTable()
    
    if not path.exists():
        return table
    
    with open(path) as f:
        data = yaml.safe_load(f)
    
    for binding_data in data.get("bindings", []):
        binding = Binding(
            agent_id=binding_data["agent_id"],
            tier=binding_data["tier"],
            match_key=binding_data["match_key"],
            match_value=binding_data["match_value"],
            priority=binding_data.get("priority", 0),
        )
        table.add(binding)
    
    return table
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/routing/__init__.py
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.routing.session_key import build_session_key
from picoclaw.routing.loader import load_bindings_from_yaml

__all__ = ["Binding", "BindingTable", "build_session_key", "load_bindings_from_yaml"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_routing_loader.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/routing/loader.py picoclaw/routing/__init__.py tests/test_routing_loader.py
git commit -m "feat(routing): add YAML loader for bindings"
```

---

## Task 7: Router

**Files:**
- Create: `picoclaw/routing/router.py`
- Modify: `picoclaw/routing/__init__.py`
- Create: `tests/test_router.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_router.py
import pytest
from unittest.mock import MagicMock, patch
from picoclaw.routing.router import Router
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.agents.config import AgentConfig
from picoclaw.agents.manager import AgentManager
from picoclaw.channels.base import InboundMessage
from picoclaw.core.config import Config


@pytest.fixture
def setup_router(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna", dm_scope="per-peer"))
    agent_manager.add_agent(AgentConfig(id="sage", name="Sage", dm_scope="per-channel-peer"))
    
    binding_table = BindingTable()
    binding_table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    binding_table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    
    from picoclaw.sessions import SessionStore
    store = SessionStore(tmp_path)
    
    return Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=[],
        command_handler_factory=lambda msgs: MagicMock(parse=MagicMock(return_value=MagicMock(handled=False))),
    )


def test_router_resolves_to_default(setup_router):
    router = setup_router
    inbound = InboundMessage(text="hello", sender_id="user1", channel="cli", peer_id="user1")
    
    with patch.object(router._agent_manager, 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Hi!"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        response = router.route(inbound)
        
        mock_create.assert_called_once()
        assert mock_create.call_args[0][0] == "luna"  # Default agent


def test_router_resolves_to_channel_binding(setup_router):
    router = setup_router
    inbound = InboundMessage(text="hello", sender_id="user1", channel="feishu", peer_id="user1")
    
    with patch.object(router._agent_manager, 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Hi!"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        response = router.route(inbound)
        
        assert mock_create.call_args[0][0] == "sage"  # Feishu channel binding
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_router.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement Router**

```python
# picoclaw/routing/router.py
from typing import Callable, TYPE_CHECKING

from picoclaw.channels.base import InboundMessage
from picoclaw.routing.binding import BindingTable
from picoclaw.routing.session_key import build_session_key
from picoclaw.core.message import Message

if TYPE_CHECKING:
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
    ):
        self._binding_table = binding_table
        self._agent_manager = agent_manager
        self._store = store
        self._tools = tools
        self._command_handler_factory = command_handler_factory

    def route(self, inbound: InboundMessage) -> str:
        # 1. Resolve agent via BindingTable
        agent_id, _ = self._binding_table.resolve(
            channel=inbound.channel,
            account_id=inbound.account_id,
            guild_id=inbound.raw.get("guild_id", ""),
            peer_id=inbound.peer_id,
        )
        agent_id = agent_id or "default"

        # 2. Get agent config for dm_scope
        agent_config = self._agent_manager.get_config(agent_id)
        if not agent_config:
            agent_config = self._agent_manager.get_config("default")

        # 3. Build session key using dm_scope
        session_key = build_session_key(
            agent_id=agent_id,
            channel=inbound.channel,
            account_id=inbound.account_id,
            peer_id=inbound.peer_id,
            dm_scope=agent_config.dm_scope,
        )

        # 4. Load/create session
        session_id = self._store.get_or_create_session(session_key)
        messages = self._store.load_session(session_id)

        # 5. Check for commands first
        commands = self._command_handler_factory(messages)
        result = commands.parse(inbound.text)
        if result.handled:
            return result.output or ""

        # 6. Create agent and run
        agent = self._agent_manager.create_agent_loop(agent_id, self._tools)
        if messages:
            agent.messages = messages
        response = agent.run(inbound.text)

        # 7. Save and return
        self._store.save_turn(agent.messages)
        return response
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/routing/__init__.py
from picoclaw.routing.binding import Binding, BindingTable
from picoclaw.routing.session_key import build_session_key
from picoclaw.routing.loader import load_bindings_from_yaml
from picoclaw.routing.router import Router

__all__ = ["Binding", "BindingTable", "build_session_key", "load_bindings_from_yaml", "Router"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_router.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/routing/router.py picoclaw/routing/__init__.py tests/test_router.py
git commit -m "feat(routing): add Router with binding resolution and dm_scope"
```

---

## Task 8: AgentManager.create_agent_loop

**Files:**
- Modify: `picoclaw/agents/manager.py`
- Modify: `tests/test_agent_manager.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/test_agent_manager.py
from unittest.mock import patch, MagicMock

def test_agent_manager_create_agent_loop(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna", personality="Friendly"))
    
    with patch("picoclaw.agents.manager.create_provider") as mock_create:
        mock_provider = MagicMock()
        mock_create.return_value = mock_provider
        
        agent = manager.create_agent_loop("luna", tools=[])
        
        assert agent is not None
        assert "You are Luna." in agent.messages[0].content


def test_agent_manager_provider_caching(global_config):
    manager = AgentManager(global_config)
    manager.add_agent(AgentConfig(id="luna", name="Luna"))
    manager.add_agent(AgentConfig(id="sage", name="Sage"))  # Same provider/model
    
    with patch("picoclaw.agents.manager.create_provider") as mock_create:
        mock_provider = MagicMock()
        mock_create.return_value = mock_provider
        
        manager.create_agent_loop("luna", tools=[])
        manager.create_agent_loop("sage", tools=[])
        
        # Should only create provider once (cached)
        assert mock_create.call_count == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_agent_manager.py -v -k create_agent`
Expected: FAIL with "AttributeError"

- [ ] **Step 3: Add create_agent_loop to AgentManager**

```python
# Add to picoclaw/agents/manager.py
from picoclaw.core.loop import AgentLoop
from picoclaw.core.message import Message
from picoclaw.providers.base import LLMProvider
from picoclaw.tools.base import Tool


def create_provider(provider_name: str, model: str, config: "Config") -> LLMProvider:
    """Create LLM provider based on name."""
    if provider_name == "anthropic":
        from picoclaw.providers.anthropic import AnthropicProvider
        return AnthropicProvider(config.anthropic_api_key, model)
    elif provider_name == "openai":
        from picoclaw.providers.openai import OpenAIProvider
        return OpenAIProvider(config.openai_api_key, model)
    else:
        raise ValueError(f"Unknown provider: {provider_name}")


class AgentManager:
    def __init__(self, global_config: "Config"):
        self._global_config = global_config
        self._agents: dict[str, AgentConfig] = {}
        self._providers: dict[str, LLMProvider] = {}
        self._ensure_default_agent()

    # ... existing methods ...

    def create_agent_loop(self, agent_id: str, tools: list[Tool]) -> AgentLoop:
        config = self._agents.get(agent_id)
        if not config:
            config = self._agents["default"]
        
        provider = self._get_or_create_provider(config)
        
        agent = AgentLoop(self._global_config, provider)
        agent.messages = [Message(role="system", content=config.system_prompt())]
        for tool in tools:
            agent.register_tool(tool)
        return agent

    def _get_or_create_provider(self, config: AgentConfig) -> LLMProvider:
        provider_name = config.provider or self._global_config.provider
        model = config.model or self._global_config.model
        cache_key = f"{provider_name}:{model}"
        
        if cache_key not in self._providers:
            self._providers[cache_key] = create_provider(
                provider_name, model, self._global_config
            )
        return self._providers[cache_key]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_agent_manager.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/agents/manager.py tests/test_agent_manager.py
git commit -m "feat(agents): add create_agent_loop with provider caching"
```

---

## Task 9: Config Changes

**Files:**
- Modify: `picoclaw/core/config.py`
- Modify: `tests/test_config.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/test_config.py
def test_config_gateway_fields_default():
    with patch.dict(os.environ, {}, clear=True):
        config = Config.load()
    assert config.gateway_enabled is False
    assert config.gateway_port == 8765
    assert config.agents_file == ".picoclaw/agents.yaml"
    assert config.bindings_file == ".picoclaw/bindings.yaml"


def test_config_gateway_from_env():
    env = {
        "PICOCLAW_GATEWAY_ENABLED": "true",
        "PICOCLAW_GATEWAY_PORT": "9000",
        "PICOCLAW_AGENTS_FILE": "custom/agents.yaml",
        "PICOCLAW_BINDINGS_FILE": "custom/bindings.yaml",
    }
    with patch.dict(os.environ, env, clear=True):
        config = Config.load()
    assert config.gateway_enabled is True
    assert config.gateway_port == 9000
    assert config.agents_file == "custom/agents.yaml"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config.py -v -k gateway`
Expected: FAIL with "AttributeError"

- [ ] **Step 3: Add gateway/routing config fields**

```python
# Add to picoclaw/core/config.py Config dataclass
    # Gateway
    gateway_enabled: bool = False
    gateway_port: int = 8765
    # Routing
    agents_file: str = ".picoclaw/agents.yaml"
    bindings_file: str = ".picoclaw/bindings.yaml"

# Add to _load_from_env()
        if gateway := os.getenv("PICOCLAW_GATEWAY_ENABLED"):
            self.gateway_enabled = gateway.lower() in ("true", "1", "yes")
        if port := os.getenv("PICOCLAW_GATEWAY_PORT"):
            self.gateway_port = int(port)
        if agents := os.getenv("PICOCLAW_AGENTS_FILE"):
            self.agents_file = agents
        if bindings := os.getenv("PICOCLAW_BINDINGS_FILE"):
            self.bindings_file = bindings
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_config.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/core/config.py tests/test_config.py
git commit -m "feat(config): add gateway and routing configuration"
```

---

## Task 10: GatewayServer

**Files:**
- Create: `picoclaw/gateway/__init__.py`
- Create: `picoclaw/gateway/server.py`
- Create: `tests/test_gateway_server.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_gateway_server.py
import pytest
import json
import asyncio
from unittest.mock import MagicMock, AsyncMock, patch
from picoclaw.gateway.server import GatewayServer


@pytest.fixture
def mock_router():
    router = MagicMock()
    router.route.return_value = "Hello from agent!"
    return router


def test_gateway_server_init(mock_router):
    server = GatewayServer(mock_router, host="localhost", port=8765)
    assert server._host == "localhost"
    assert server._port == 8765


@pytest.mark.asyncio
async def test_gateway_handle_chat_message(mock_router):
    server = GatewayServer(mock_router)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "chat",
        "params": {"text": "hello", "peer_id": "user1"},
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert result["jsonrpc"] == "2.0"
    assert result["result"] == "Hello from agent!"
    assert result["id"] == 1


@pytest.mark.asyncio
async def test_gateway_handle_invalid_json(mock_router):
    server = GatewayServer(mock_router)
    
    response = await server._handle_message("not json")
    result = json.loads(response)
    
    assert "error" in result
    assert result["error"]["code"] == -32700  # Parse error


@pytest.mark.asyncio
async def test_gateway_handle_unknown_method(mock_router):
    server = GatewayServer(mock_router)
    
    request = json.dumps({
        "jsonrpc": "2.0",
        "method": "unknown",
        "id": 1
    })
    
    response = await server._handle_message(request)
    result = json.loads(response)
    
    assert "error" in result
    assert result["error"]["code"] == -32601  # Method not found
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_gateway_server.py -v`
Expected: FAIL with "ModuleNotFoundError"

- [ ] **Step 3: Implement GatewayServer**

```python
# picoclaw/gateway/__init__.py
from picoclaw.gateway.server import GatewayServer

__all__ = ["GatewayServer"]
```

```python
# picoclaw/gateway/server.py
import json
import logging
import asyncio
from typing import TYPE_CHECKING

import websockets

from picoclaw.channels.base import InboundMessage

if TYPE_CHECKING:
    from picoclaw.routing.router import Router

logger = logging.getLogger(__name__)


class GatewayServer:
    def __init__(self, router: "Router", host: str = "0.0.0.0", port: int = 8765):
        self._router = router
        self._host = host
        self._port = port
        self._server = None

    async def start(self) -> None:
        self._server = await websockets.serve(
            self._handle_connection, self._host, self._port
        )
        logger.info(f"Gateway server started on ws://{self._host}:{self._port}")

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_connection(self, websocket):
        async for message in websocket:
            response = await self._handle_message(message)
            await websocket.send(response)

    async def _handle_message(self, raw: str) -> str:
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            return self._error_response(-32700, "Parse error", None)

        req_id = req.get("id")
        method = req.get("method")

        if method == "chat":
            return await self._handle_chat(req, req_id)
        elif method == "agents":
            return await self._handle_agents(req_id)
        elif method == "bindings":
            return await self._handle_bindings(req_id)
        else:
            return self._error_response(-32601, f"Method not found: {method}", req_id)

    async def _handle_chat(self, req: dict, req_id) -> str:
        params = req.get("params", {})
        inbound = InboundMessage(
            text=params.get("text", ""),
            sender_id=params.get("peer_id", "anonymous"),
            channel=params.get("channel", "gateway"),
            account_id=params.get("account_id", "gateway"),
            peer_id=params.get("peer_id", "anonymous"),
        )
        
        # Run in executor to not block event loop
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, self._router.route, inbound)
        
        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    async def _handle_agents(self, req_id) -> str:
        agents = self._router._agent_manager.list_agents()
        result = [{"id": a.id, "name": a.name} for a in agents]
        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    async def _handle_bindings(self, req_id) -> str:
        bindings = self._router._binding_table.list_bindings()
        result = [
            {"agent_id": b.agent_id, "tier": b.tier, "match_key": b.match_key, "match_value": b.match_value}
            for b in bindings
        ]
        return json.dumps({"jsonrpc": "2.0", "result": result, "id": req_id})

    def _error_response(self, code: int, message: str, req_id) -> str:
        return json.dumps({
            "jsonrpc": "2.0",
            "error": {"code": code, "message": message},
            "id": req_id
        })
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_gateway_server.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/gateway/ tests/test_gateway_server.py
git commit -m "feat(gateway): add WebSocket server with JSON-RPC 2.0"
```

---

## Task 11: CLI Integration

**Files:**
- Modify: `picoclaw/cli/main.py`

- [ ] **Step 1: Refactor main.py to use Router**

```python
# picoclaw/cli/main.py
import sys
import asyncio
from pathlib import Path
from threading import Thread
from rich.console import Console

from picoclaw.core import Config, AgentLoop
from picoclaw.providers.anthropic import AnthropicProvider
from picoclaw.providers.openai import OpenAIProvider
from picoclaw.tools import discover_tools, get_all_tools
from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard, CommandHandler
from picoclaw.channels import CLIChannel, FeishuChannel, ChannelManager
from picoclaw.routing import BindingTable, Router, load_bindings_from_yaml, Binding
from picoclaw.agents import AgentManager


def main() -> int:
    console = Console()
    config = Config.load()

    # Initialize sessions
    sessions_dir = Path(config.sessions_dir or ".picoclaw/sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    store = SessionStore(sessions_dir)

    token_counter = TokenCounter(config.provider, config.model)
    guard = ContextGuard(token_counter, None)  # Provider set later

    # Load agents
    agent_manager = AgentManager(config)
    agents_path = Path(config.agents_file)
    if agents_path.exists():
        agent_manager.load_from_yaml(agents_path)

    # Load bindings
    bindings_path = Path(config.bindings_file)
    if bindings_path.exists():
        binding_table = load_bindings_from_yaml(bindings_path)
    else:
        binding_table = BindingTable()
        binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))

    # Register tools
    discover_tools(plugins_dir=config.plugins_dir)
    tools = get_all_tools()

    # Command handler factory
    def command_handler_factory(messages):
        return CommandHandler(store, guard, messages)

    # Create router
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=tools,
        command_handler_factory=command_handler_factory,
    )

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

    # Start gateway if enabled
    if config.gateway_enabled:
        from picoclaw.gateway import GatewayServer
        gateway = GatewayServer(router, port=config.gateway_port)
        
        def run_gateway():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(gateway.start())
            loop.run_forever()
        
        gateway_thread = Thread(target=run_gateway, daemon=True)
        gateway_thread.start()
        console.print(f"[dim]Gateway: ws://localhost:{config.gateway_port}[/dim]")

    console.print(f"[bold]PicoClaw v0.1.0[/bold] | {config.provider} ({config.model})")
    console.print(f"Channels: {', '.join(config.enabled_channels)} | Type /help for commands\n")

    # Start channels
    manager.start_all()

    try:
        while True:
            msg = manager.receive()
            if msg is None:
                continue
            response = router.route(msg)
            channel = manager.get(msg.channel)
            if channel:
                channel.send(msg.peer_id, response)
    except KeyboardInterrupt:
        console.print("\n[dim]Bye![/dim]")
    finally:
        manager.stop_all()

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run all tests**

Run: `pytest tests/ -v`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "refactor(cli): integrate Router and Gateway"
```

---

## Task 12: New CLI Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`
- Modify: `tests/test_commands.py`

- [ ] **Step 1: Add /agents, /bindings, /route commands**

```python
# Add to picoclaw/sessions/commands.py

# In CommandHandler.__init__, add:
self._router = router  # Optional, passed in

# Add new command handlers:
def _handle_agents(self, args: str) -> CommandResult:
    if not self._router:
        return CommandResult(handled=True, output="Router not available")
    
    agents = self._router._agent_manager.list_agents()
    lines = ["Configured agents:"]
    for a in agents:
        lines.append(f"  {a.id}: {a.name} (dm_scope={a.dm_scope})")
    return CommandResult(handled=True, output="\n".join(lines))

def _handle_bindings(self, args: str) -> CommandResult:
    if not self._router:
        return CommandResult(handled=True, output="Router not available")
    
    bindings = self._router._binding_table.list_bindings()
    lines = ["Route bindings:"]
    for b in bindings:
        lines.append(f"  T{b.tier} {b.match_key}={b.match_value} → {b.agent_id}")
    return CommandResult(handled=True, output="\n".join(lines))

def _handle_route(self, args: str) -> CommandResult:
    if not self._router:
        return CommandResult(handled=True, output="Router not available")
    
    parts = args.split()
    if len(parts) < 2:
        return CommandResult(handled=True, output="Usage: /route <channel> <peer_id>")
    
    channel, peer_id = parts[0], parts[1]
    agent_id, binding = self._router._binding_table.resolve(
        channel=channel, account_id="", guild_id="", peer_id=peer_id
    )
    
    if agent_id:
        return CommandResult(handled=True, output=f"Would route to: {agent_id}")
    return CommandResult(handled=True, output="No matching binding found")
```

- [ ] **Step 2: Run tests**

Run: `pytest tests/test_commands.py -v`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add picoclaw/sessions/commands.py tests/test_commands.py
git commit -m "feat(commands): add /agents, /bindings, /route commands"
```

---

## Task 13: Integration Tests

**Files:**
- Create: `tests/test_routing_integration.py`

- [ ] **Step 1: Write integration tests**

```python
# tests/test_routing_integration.py
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from picoclaw.routing import Router, BindingTable, Binding, load_bindings_from_yaml
from picoclaw.agents import AgentManager, AgentConfig
from picoclaw.channels.base import InboundMessage
from picoclaw.sessions import SessionStore
from picoclaw.core.config import Config


@pytest.fixture
def full_setup(tmp_path):
    config = Config()
    config.provider = "openai"
    config.model = "gpt-4"
    config.openai_api_key = "test-key"
    
    # Setup agents
    agent_manager = AgentManager(config)
    agent_manager.add_agent(AgentConfig(id="luna", name="Luna", dm_scope="per-peer"))
    agent_manager.add_agent(AgentConfig(id="sage", name="Sage", dm_scope="per-channel-peer"))
    
    # Setup bindings
    binding_table = BindingTable()
    binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))
    binding_table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    binding_table.add(Binding("luna", tier=1, match_key="peer_id", match_value="cli:vip-user"))
    
    store = SessionStore(tmp_path)
    
    return {
        "config": config,
        "agent_manager": agent_manager,
        "binding_table": binding_table,
        "store": store,
    }


def test_full_routing_flow(full_setup):
    router = Router(
        binding_table=full_setup["binding_table"],
        agent_manager=full_setup["agent_manager"],
        store=full_setup["store"],
        tools=[],
        command_handler_factory=lambda msgs: MagicMock(parse=MagicMock(return_value=MagicMock(handled=False))),
    )
    
    with patch.object(full_setup["agent_manager"], 'create_agent_loop') as mock_create:
        mock_agent = MagicMock()
        mock_agent.run.return_value = "Response"
        mock_agent.messages = []
        mock_create.return_value = mock_agent
        
        # CLI user -> default
        inbound = InboundMessage(text="hi", sender_id="user1", channel="cli", peer_id="user1")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "default"
        
        # Feishu user -> sage
        inbound = InboundMessage(text="hi", sender_id="user1", channel="feishu", peer_id="user1")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "sage"
        
        # VIP CLI user -> luna
        inbound = InboundMessage(text="hi", sender_id="vip-user", channel="cli", peer_id="vip-user")
        router.route(inbound)
        assert mock_create.call_args[0][0] == "luna"


def test_dm_scope_session_isolation(full_setup):
    store = full_setup["store"]
    
    # per-peer: same session regardless of channel
    from picoclaw.routing.session_key import build_session_key
    
    key1 = build_session_key("luna", "cli", "acc1", "user1", "per-peer")
    key2 = build_session_key("luna", "feishu", "acc2", "user1", "per-peer")
    assert key1 == key2  # Same user, same session
    
    # per-channel-peer: different session per channel
    key1 = build_session_key("sage", "cli", "acc1", "user1", "per-channel-peer")
    key2 = build_session_key("sage", "feishu", "acc2", "user1", "per-channel-peer")
    assert key1 != key2  # Different channels, different sessions
```

- [ ] **Step 2: Run integration tests**

Run: `pytest tests/test_routing_integration.py -v`
Expected: PASS

- [ ] **Step 3: Run full test suite**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_routing_integration.py
git commit -m "test(routing): add integration tests"
```

---

## Summary

| Task | Description | Tests |
|------|-------------|-------|
| 1 | Add dependencies | - |
| 2 | AgentConfig dataclass | 4 |
| 3 | Binding & BindingTable | 8 |
| 4 | build_session_key with dm_scope | 5 |
| 5 | AgentManager | 5 |
| 6 | YAML loader for bindings | 2 |
| 7 | Router | 2 |
| 8 | AgentManager.create_agent_loop | 2 |
| 9 | Config changes | 2 |
| 10 | GatewayServer | 4 |
| 11 | CLI integration | - |
| 12 | New CLI commands | 3 |
| 13 | Integration tests | 2 |

**Total: ~39 tests**
