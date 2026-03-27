# PicoClaw — project management
# Usage: make <target>

PYTHON     := .venv/bin/python
PIP        := .venv/bin/pip
PYTEST     := $(PYTHON) -m pytest
RUFF       := $(PYTHON) -m ruff
PICOCLAW   := $(PYTHON) -m picoclaw
TUI        := $(PYTHON) -m picoclaw.tui.main

GW_HOST    ?= localhost
GW_PORT    ?= 8765

.PHONY: help install install-dev start serve tui test test-fast lint fmt \
        clean logs status commit

# ─── default ─────────────────────────────────────────────────────────────────

help:          ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n\nTargets:\n"} \
	/^[a-zA-Z_-]+:.*?##/ { printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ─── setup ───────────────────────────────────────────────────────────────────

install:       ## Install runtime dependencies
	$(PIP) install -e .

install-dev:   ## Install runtime + dev dependencies
	$(PIP) install -e ".[dev]"

# ─── run ─────────────────────────────────────────────────────────────────────

start:         ## Start full stack (gateway + CLI in same process)
	$(PICOCLAW)

serve:         ## Start gateway only (no CLI channel — headless)
	PICOCLAW_CHANNELS="" PICOCLAW_GATEWAY_ENABLED=true PICOCLAW_GATEWAY_PORT=$(GW_PORT) \
	$(PICOCLAW)

tui:           ## Connect TUI to a running gateway
	$(TUI) --host $(GW_HOST) --port $(GW_PORT)

# ─── split workflow ───────────────────────────────────────────────────────────
# 1. Terminal A: make serve
# 2. Terminal B: make tui

# ─── test ────────────────────────────────────────────────────────────────────

test:          ## Run full test suite
	$(PYTEST) tests/ -v

test-fast:     ## Run tests, stop on first failure
	$(PYTEST) tests/ -x -q

test-scheduling: ## Run scheduling-specific tests only
	$(PYTEST) tests/test_scheduling_tool.py tests/test_cron.py \
	          tests/test_cron_concurrency.py tests/test_heartbeat.py \
	          tests/test_heartbeat_concurrency.py -v

# ─── quality ─────────────────────────────────────────────────────────────────

lint:          ## Run ruff linter
	$(RUFF) check picoclaw/ tests/

fmt:           ## Auto-fix and format with ruff
	$(RUFF) check --fix picoclaw/ tests/
	$(RUFF) format picoclaw/ tests/

# ─── ops ─────────────────────────────────────────────────────────────────────

logs:          ## Tail the PicoClaw log file
	tail -f .picoclaw/logs/picoclaw.log

status:        ## Show heartbeat + cron status via the scheduling tool (requires running gateway)
	@echo '{"jsonrpc":"2.0","method":"chat","params":{"text":"what is my heartbeat status and list my cron jobs","peer_id":"make"},"id":1}' \
	| $(PYTHON) -c "import asyncio, json, sys; import websockets; \
	  async def run(): \
	    async with websockets.connect('ws://$(GW_HOST):$(GW_PORT)') as ws: \
	      await ws.send(sys.stdin.read()); print(json.loads(await ws.recv()).get('result','')); \
	  asyncio.run(run())"

clean:         ## Remove Python cache files
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true

# ─── git ─────────────────────────────────────────────────────────────────────

commit:        ## Stage all tracked changes and commit (MSG= required)
	@test -n "$(MSG)" || (echo "Usage: make commit MSG='your message'" && exit 1)
	git add -u
	git commit -m "$(MSG)"
