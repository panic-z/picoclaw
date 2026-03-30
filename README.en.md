# PicoClaw

> Building an AI agent framework from scratch — a learning project　[中文](README.md)

This is a **learning-oriented personal project**. The goal is to deeply understand how an AI agent framework works by implementing one from the ground up.

Reference: [shareAI-lab/claw0](https://github.com/shareAI-lab/claw0)

## What's being learned?

| Module | Core concepts |
|--------|---------------|
| **Agent Loop** | Tool-use cycles, multi-turn conversation management, safety-level control |
| **Multi-channel delivery** | CLI / Feishu / Telegram / Discord / WebSocket |
| **Proactive behavior** | Heartbeat service, cron scheduling, standing orders |
| **World awareness** | RSS, GitHub, calendar, local Git, system-state monitors |
| **Memory system** | Working memory, episodic memory, auto-extraction & consolidation, semantic search |
| **Sub-agent spawning** | Isolated sessions, depth limits, result delivery |
| **Resilience** | API key rotation, model fallback chains, context truncation |
| **Adaptive intelligence** | Interaction pattern tracking, notification budgets, adaptive tone |

## Project Structure

```
picoclaw/
├── picoclaw/
│   ├── core/           # Agent loop & configuration
│   ├── providers/      # LLM integrations (Anthropic / OpenAI)
│   ├── tools/          # Tool system (registry, decorators, built-ins)
│   ├── agents/         # Agent lifecycle management
│   ├── channels/       # Multi-channel delivery (CLI / Feishu / Telegram / Discord / WS)
│   ├── memory/         # Memory system (store, search, extraction, consolidation)
│   ├── scheduling/     # Proactive scheduling (heartbeat, cron)
│   ├── monitors/       # World awareness (RSS / GitHub / calendar / Git / system)
│   ├── spawning/       # Sub-agent spawning
│   ├── resilience/     # Resilience (key rotation, model fallback)
│   ├── adaptive/       # Adaptive intelligence (pattern tracking, notification budget, sentiment)
│   ├── cli/            # CLI entry point
│   └── tui/            # Terminal UI entry point
├── tests/              # Test suite
├── docs/               # Feature documentation
└── pyproject.toml
```

## Tech Stack

- **Language:** Python 3.11+
- **LLM:** Anthropic SDK, OpenAI SDK
- **Web / WS:** Flask, websockets
- **Async:** asyncio, aiohttp
- **Persistence:** JSONL (no SQLite dependency)
- **Terminal UI:** Rich
- **Scheduling:** croniter, APScheduler
- **Config:** YAML, Pydantic
- **Testing:** pytest, pytest-asyncio
- **Linting:** Ruff

## Installation

**Prerequisites:** Python 3.11+

```bash
# Clone the repository
git clone <repo-url>
cd picoclaw

# Create a virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# Install dependencies
pip install -e .

# Dev dependencies (tests + lint)
pip install -e ".[dev]"
```

## Configuration

Create a `.env` file in the project root:

```env
ANTHROPIC_API_KEY=your_key_here
# or
OPENAI_API_KEY=your_key_here
```

## Usage

```bash
# CLI mode
picoclaw

# Terminal UI mode
picoclaw-tui
```

## Development

```bash
# Run tests
pytest

# Run async tests verbosely
pytest tests/ -v

# Lint
ruff check picoclaw/

# Format
ruff format picoclaw/
```

## Built-in Tools

| Tool | Description |
|------|-------------|
| `files` | File read/write, directory operations |
| `shell` | Shell command execution |
| `web` | HTTP requests, web scraping |
| `scheduling` | Scheduled task management |
| `spawning` | Sub-agent spawning |
| `workspace` | Workspace management |

## Runtime Data

Runtime data is stored in the `.picoclaw/` directory:

```
.picoclaw/
├── agents/     # Agent configs & state
├── sessions/   # Conversation history
├── memory/     # Memory store (JSONL)
├── logs/       # Runtime logs
└── delivery/   # Message delivery records
```

---

*Not aiming for production-readiness — just to read it, write it, and understand it.*
