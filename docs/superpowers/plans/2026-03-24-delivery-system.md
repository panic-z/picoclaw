# Delivery System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add crash-safe, retry-capable message delivery with disk persistence.

**Architecture:** Write-ahead queue with atomic writes, background runner with exponential backoff, smart message chunking.

**Tech Stack:** Python dataclasses, JSON persistence, threading

---

## Task 1: DeliveryQueue Core

**Files:**
- Create: `picoclaw/delivery/__init__.py`
- Create: `picoclaw/delivery/queue.py`
- Test: `tests/test_delivery.py`

- [ ] **Step 1: Create delivery package**

```python
# picoclaw/delivery/__init__.py
from .queue import DeliveryQueue, QueuedDelivery

__all__ = ["DeliveryQueue", "QueuedDelivery"]
```

- [ ] **Step 2: Write test for enqueue**

```python
# tests/test_delivery.py
import pytest
from pathlib import Path
from picoclaw.delivery import DeliveryQueue

@pytest.fixture
def queue(tmp_path):
    return DeliveryQueue(tmp_path / "delivery")

def test_enqueue_creates_file(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    assert (queue.queue_dir / f"{delivery_id}.json").exists()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `pytest tests/test_delivery.py::test_enqueue_creates_file -v`
Expected: FAIL with import error

- [ ] **Step 4: Implement QueuedDelivery and enqueue**

```python
# picoclaw/delivery/queue.py
import json
import os
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path

@dataclass
class QueuedDelivery:
    id: str
    channel: str
    to: str
    text: str
    enqueued_at: float
    next_retry_at: float = 0.0
    retry_count: int = 0
    last_error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "QueuedDelivery":
        return cls(**data)


class DeliveryQueue:
    def __init__(self, queue_dir: Path):
        self.queue_dir = Path(queue_dir)
        self.failed_dir = self.queue_dir / "failed"
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.failed_dir.mkdir(parents=True, exist_ok=True)

    def enqueue(self, channel: str, to: str, text: str) -> str:
        delivery_id = uuid.uuid4().hex[:12]
        entry = QueuedDelivery(
            id=delivery_id,
            channel=channel,
            to=to,
            text=text,
            enqueued_at=time.time(),
        )
        self._write_entry(entry)
        return delivery_id

    def _write_entry(self, entry: QueuedDelivery) -> None:
        final_path = self.queue_dir / f"{entry.id}.json"
        tmp_path = self.queue_dir / f".tmp.{os.getpid()}.{entry.id}.json"
        data = json.dumps(entry.to_dict(), indent=2, ensure_ascii=False)
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp_path), str(final_path))
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_delivery.py::test_enqueue_creates_file -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/delivery/ tests/test_delivery.py
git commit -m "feat(delivery): add DeliveryQueue with atomic enqueue"
```

---

## Task 2: Queue ack/fail/load

**Files:**
- Modify: `picoclaw/delivery/queue.py`
- Test: `tests/test_delivery.py`

- [ ] **Step 1: Write tests for ack, fail, load_pending**

```python
# tests/test_delivery.py (append)
def test_ack_deletes_file(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    queue.ack(delivery_id)
    assert not (queue.queue_dir / f"{delivery_id}.json").exists()

def test_load_pending_returns_entries(queue):
    queue.enqueue("cli", "user1", "msg1")
    queue.enqueue("cli", "user2", "msg2")
    pending = queue.load_pending()
    assert len(pending) == 2

def test_load_pending_skips_tmp_files(queue):
    queue.enqueue("cli", "user1", "msg1")
    (queue.queue_dir / ".tmp.999.fake.json").write_text("{}")
    pending = queue.load_pending()
    assert len(pending) == 1

def test_fail_increments_retry(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    queue.fail(delivery_id, "timeout")
    entry = queue._read_entry(delivery_id)
    assert entry.retry_count == 1
    assert entry.last_error == "timeout"
    assert entry.next_retry_at > time.time()

def test_fail_moves_to_failed_after_max(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    for i in range(5):
        queue.fail(delivery_id, f"error {i}")
    assert not (queue.queue_dir / f"{delivery_id}.json").exists()
    assert (queue.failed_dir / f"{delivery_id}.json").exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_delivery.py -v`
Expected: FAIL

- [ ] **Step 3: Implement ack, fail, load_pending, _read_entry**

```python
# picoclaw/delivery/queue.py (add to DeliveryQueue class)
import random

BACKOFF_MS = [5_000, 25_000, 120_000, 600_000]
MAX_RETRIES = 5

def compute_backoff_ms(retry_count: int) -> int:
    if retry_count <= 0:
        return 0
    idx = min(retry_count - 1, len(BACKOFF_MS) - 1)
    base = BACKOFF_MS[idx]
    jitter = random.randint(-base // 5, base // 5)
    return max(0, base + jitter)

# Add these methods to DeliveryQueue:
    def ack(self, delivery_id: str) -> None:
        path = self.queue_dir / f"{delivery_id}.json"
        if path.exists():
            path.unlink()

    def _read_entry(self, delivery_id: str) -> QueuedDelivery:
        path = self.queue_dir / f"{delivery_id}.json"
        with open(path, encoding="utf-8") as f:
            return QueuedDelivery.from_dict(json.load(f))

    def fail(self, delivery_id: str, error: str) -> None:
        entry = self._read_entry(delivery_id)
        entry.retry_count += 1
        entry.last_error = error
        if entry.retry_count >= MAX_RETRIES:
            self.move_to_failed(delivery_id)
            return
        backoff_ms = compute_backoff_ms(entry.retry_count)
        entry.next_retry_at = time.time() + backoff_ms / 1000.0
        self._write_entry(entry)

    def move_to_failed(self, delivery_id: str) -> None:
        src = self.queue_dir / f"{delivery_id}.json"
        dst = self.failed_dir / f"{delivery_id}.json"
        if src.exists():
            os.replace(str(src), str(dst))

    def load_pending(self) -> list[QueuedDelivery]:
        entries = []
        for path in self.queue_dir.glob("*.json"):
            if path.name.startswith(".tmp."):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    entries.append(QueuedDelivery.from_dict(json.load(f)))
            except (json.JSONDecodeError, KeyError):
                continue
        return entries
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_delivery.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/delivery/queue.py tests/test_delivery.py
git commit -m "feat(delivery): add ack, fail, load_pending with backoff"
```

---

## Task 3: Message Chunking

**Files:**
- Create: `picoclaw/delivery/chunking.py`
- Modify: `picoclaw/delivery/__init__.py`
- Test: `tests/test_chunking.py`

- [ ] **Step 1: Write chunking tests**

```python
# tests/test_chunking.py
from picoclaw.delivery import chunk_message

def test_chunk_short_message():
    result = chunk_message("Hello", 100)
    assert result == ["Hello"]

def test_chunk_unlimited():
    result = chunk_message("Hello" * 1000, 0)
    assert result == ["Hello" * 1000]

def test_chunk_at_paragraph():
    text = "Para one.\n\nPara two.\n\nPara three."
    result = chunk_message(text, 20)
    assert len(result) >= 2
    assert "Para one." in result[0]

def test_chunk_preserves_code_fence():
    text = "Before\n\n```python\ncode here\n```\n\nAfter"
    result = chunk_message(text, 50)
    for chunk in result:
        if "```" in chunk:
            assert chunk.count("```") % 2 == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_chunking.py -v`
Expected: FAIL

- [ ] **Step 3: Implement chunk_message**

```python
# picoclaw/delivery/chunking.py
import re

def chunk_message(text: str, max_len: int) -> list[str]:
    if max_len == 0 or len(text) <= max_len:
        return [text]

    chunks = []
    remaining = text

    while remaining:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            break

        chunk = remaining[:max_len]
        split_at = _find_split_point(chunk, remaining, max_len)
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()

    return [c for c in chunks if c]


def _find_split_point(chunk: str, full_text: str, max_len: int) -> int:
    fence_pattern = re.compile(r"```")
    fences_in_chunk = list(fence_pattern.finditer(chunk))

    if len(fences_in_chunk) % 2 == 1:
        last_fence = fences_in_chunk[-1].start()
        para_before = chunk.rfind("\n\n", 0, last_fence)
        if para_before > max_len // 4:
            return para_before

    para_break = chunk.rfind("\n\n")
    if para_break > max_len // 4:
        return para_break + 2

    line_break = chunk.rfind("\n")
    if line_break > max_len // 4:
        return line_break + 1

    return max_len


def _count_fences(text: str) -> int:
    return len(re.findall(r"```", text))
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/delivery/__init__.py
from .queue import DeliveryQueue, QueuedDelivery
from .chunking import chunk_message

__all__ = ["DeliveryQueue", "QueuedDelivery", "chunk_message"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_chunking.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/delivery/ tests/test_chunking.py
git commit -m "feat(delivery): add smart message chunking"
```

---

## Task 4: DeliveryRunner

**Files:**
- Create: `picoclaw/delivery/runner.py`
- Modify: `picoclaw/delivery/__init__.py`
- Test: `tests/test_delivery.py`

- [ ] **Step 1: Write runner tests**

```python
# tests/test_delivery.py (append)
import time
from unittest.mock import MagicMock
from picoclaw.delivery import DeliveryRunner

def test_runner_delivers_pending(tmp_path):
    queue = DeliveryQueue(tmp_path / "delivery")
    gateway = MagicMock()
    channel = MagicMock()
    channel.send.return_value = True
    gateway.get_channel.return_value = channel

    runner = DeliveryRunner(queue, gateway)
    queue.enqueue("cli", "user1", "Hello")

    runner._process_pending()

    channel.send.assert_called_once_with("user1", "Hello")
    assert len(queue.load_pending()) == 0

def test_runner_retries_on_failure(tmp_path):
    queue = DeliveryQueue(tmp_path / "delivery")
    gateway = MagicMock()
    channel = MagicMock()
    channel.send.side_effect = Exception("network error")
    gateway.get_channel.return_value = channel

    runner = DeliveryRunner(queue, gateway)
    delivery_id = queue.enqueue("cli", "user1", "Hello")

    runner._process_pending()

    entry = queue._read_entry(delivery_id)
    assert entry.retry_count == 1
    assert entry.last_error == "network error"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_delivery.py::test_runner_delivers_pending -v`
Expected: FAIL

- [ ] **Step 3: Implement DeliveryRunner**

```python
# picoclaw/delivery/runner.py
import time
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway
    from .queue import DeliveryQueue

logger = logging.getLogger(__name__)


class DeliveryRunner:
    def __init__(self, queue: "DeliveryQueue", gateway: "Gateway"):
        self.queue = queue
        self.gateway = gateway
        self.total_attempted = 0
        self.total_succeeded = 0
        self.total_failed = 0
        self._shutdown = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._cleanup_orphans()
        self._shutdown.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        if self._thread:
            self._thread.join(timeout=5)

    def stats(self) -> dict:
        return {
            "pending": len(self.queue.load_pending()),
            "attempted": self.total_attempted,
            "succeeded": self.total_succeeded,
            "failed": self.total_failed,
        }

    def _cleanup_orphans(self) -> None:
        for path in self.queue.queue_dir.glob(".tmp.*"):
            try:
                path.unlink()
            except OSError:
                pass

    def _run_loop(self) -> None:
        while not self._shutdown.is_set():
            self._process_pending()
            self._shutdown.wait(timeout=1)

    def _process_pending(self) -> None:
        pending = self.queue.load_pending()
        now = time.time()
        for entry in pending:
            if entry.next_retry_at > now:
                continue
            self._deliver(entry)

    def _deliver(self, entry) -> None:
        self.total_attempted += 1
        channel = self.gateway.get_channel(entry.channel)
        if not channel:
            self.queue.fail(entry.id, f"channel not found: {entry.channel}")
            self.total_failed += 1
            return

        start = time.time()
        try:
            channel.send(entry.to, entry.text)
            self.queue.ack(entry.id)
            self.total_succeeded += 1
            self._log_delivery(entry, "ok", time.time() - start)
        except Exception as e:
            self.queue.fail(entry.id, str(e))
            self.total_failed += 1
            self._log_delivery(entry, "error", time.time() - start, str(e))
            logger.error("Delivery %s failed: %s", entry.id, e)

    def _log_delivery(self, entry, status: str, duration: float, error: str | None = None) -> None:
        import json
        log_path = self.queue.queue_dir / "delivery.jsonl"
        record = {
            "id": entry.id,
            "channel": entry.channel,
            "to": entry.to,
            "status": status,
            "duration": round(duration, 3),
            "timestamp": datetime.now().isoformat(),
        }
        if error:
            record["error"] = error
            record["retry"] = entry.retry_count
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError:
            pass
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/delivery/__init__.py
from .queue import DeliveryQueue, QueuedDelivery
from .chunking import chunk_message
from .runner import DeliveryRunner

__all__ = ["DeliveryQueue", "QueuedDelivery", "chunk_message", "DeliveryRunner"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_delivery.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/delivery/ tests/test_delivery.py
git commit -m "feat(delivery): add DeliveryRunner with retry loop"
```

---

## Task 5: Channel max_message_length

**Files:**
- Modify: `picoclaw/channels/base.py`
- Modify: `picoclaw/channels/cli.py`
- Modify: `picoclaw/channels/feishu.py`

- [ ] **Step 1: Add max_message_length to base**

```python
# picoclaw/channels/base.py - add to Channel class
class Channel(ABC):
    name: str = "unknown"
    max_message_length: int = 0  # 0 = unlimited
```

- [ ] **Step 2: Set CLI max_message_length**

```python
# picoclaw/channels/cli.py - add to CLIChannel class
class CLIChannel(Channel):
    name = "cli"
    max_message_length = 0  # unlimited
```

- [ ] **Step 3: Set Feishu max_message_length**

```python
# picoclaw/channels/feishu.py - add to FeishuChannel class
class FeishuChannel(Channel):
    name = "feishu"
    max_message_length = 30000
```

- [ ] **Step 4: Commit**

```bash
git add picoclaw/channels/
git commit -m "feat(channels): add max_message_length property"
```

---

## Task 6: Gateway Integration

**Files:**
- Modify: `picoclaw/gateway/server.py`
- Test: `tests/test_delivery_integration.py`

- [ ] **Step 1: Write integration test**

```python
# tests/test_delivery_integration.py
import time
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from picoclaw.delivery import DeliveryQueue, DeliveryRunner
from picoclaw.gateway.server import Gateway
from picoclaw.channels.base import InboundMessage

def test_gateway_enqueues_response(tmp_path):
    router = MagicMock()
    router.route.return_value = "Hello response"
    gateway = Gateway(router)

    queue = DeliveryQueue(tmp_path / "delivery")
    gateway.set_delivery_queue(queue)

    channel = MagicMock()
    channel.name = "cli"
    channel.max_message_length = 0
    gateway.register_channel(channel)

    msg = InboundMessage(text="Hi", sender_id="u1", channel="cli", peer_id="u1")
    gateway._handle_inbound_sync(msg)

    pending = queue.load_pending()
    assert len(pending) == 1
    assert pending[0].text == "Hello response"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_delivery_integration.py -v`
Expected: FAIL

- [ ] **Step 3: Modify Gateway to use delivery queue**

```python
# picoclaw/gateway/server.py - add these changes:

# Add import at top
from picoclaw.delivery import chunk_message

# Add to Gateway.__init__:
    self._delivery_queue = None

# Add method:
    def set_delivery_queue(self, queue) -> None:
        self._delivery_queue = queue

# Add sync handler for testing:
    def _handle_inbound_sync(self, message: InboundMessage) -> None:
        response = self._route_with_lock(message)
        channel, peer_id = self._resolve_output(message)
        if channel and self._delivery_queue:
            for chunk in chunk_message(response, channel.max_message_length):
                self._delivery_queue.enqueue(channel.name, peer_id, chunk)
        elif channel:
            channel.send(peer_id, response)

# Modify _handle_inbound to use queue:
    async def _handle_inbound(self, message: InboundMessage) -> None:
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(None, self._route_with_lock, message)
        channel, peer_id = self._resolve_output(message)
        if channel and self._delivery_queue:
            for chunk in chunk_message(response, channel.max_message_length):
                self._delivery_queue.enqueue(channel.name, peer_id, chunk)
        elif channel:
            await loop.run_in_executor(None, channel.send, peer_id, response)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_delivery_integration.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/gateway/server.py tests/test_delivery_integration.py
git commit -m "feat(gateway): integrate delivery queue"
```

---

## Task 7: Heartbeat/Cron Integration

**Files:**
- Modify: `picoclaw/scheduling/heartbeat.py`
- Modify: `picoclaw/scheduling/cron.py`

- [ ] **Step 1: Update HeartbeatService**

```python
# picoclaw/scheduling/heartbeat.py
# Add delivery_queue parameter to __init__:
    def __init__(self, ..., delivery_queue=None):
        ...
        self._delivery_queue = delivery_queue

# Replace channel.send() with queue in _execute():
    if self._delivery_queue:
        self._delivery_queue.enqueue(self.channel, "system", content)
    else:
        output_channel = self.gateway.get_channel(self.gateway._output_channel)
        if output_channel:
            output_channel.send("system", content)
```

- [ ] **Step 2: Update CronService**

```python
# picoclaw/scheduling/cron.py
# Add delivery_queue parameter to __init__:
    def __init__(self, ..., delivery_queue=None):
        ...
        self._delivery_queue = delivery_queue

# Replace channel.send() with queue in _run_job():
    if self._delivery_queue and response:
        self._delivery_queue.enqueue("cron", "system", response)
    elif response:
        output_channel = self.gateway.get_channel(self.gateway._output_channel)
        if output_channel:
            output_channel.send("system", response)
```

- [ ] **Step 3: Commit**

```bash
git add picoclaw/scheduling/
git commit -m "feat(scheduling): use delivery queue for output"
```

---

## Task 8: CLI Wiring

**Files:**
- Modify: `picoclaw/cli/main.py`

- [ ] **Step 1: Wire up delivery system**

```python
# picoclaw/cli/main.py
# Add import:
from picoclaw.delivery import DeliveryQueue, DeliveryRunner

# After gateway creation, add:
    delivery_queue = DeliveryQueue(Path(".picoclaw/delivery"))
    delivery_runner = DeliveryRunner(delivery_queue, gateway)
    gateway.set_delivery_queue(delivery_queue)

# Pass to services:
    heartbeat_service = HeartbeatService(..., delivery_queue=delivery_queue)
    cron_service = CronService(..., delivery_queue=delivery_queue)

# Start runner after gateway:
    delivery_runner.start()

# Stop runner in finally block:
    delivery_runner.stop()
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat(cli): wire up delivery system"
```

---

## Task 9: Slash Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`

- [ ] **Step 1: Add delivery_queue to CommandHandler**

```python
# picoclaw/sessions/commands.py
# Add to __init__ parameters:
    delivery_queue=None,
    delivery_runner=None,

# Add to self:
    self.delivery_queue = delivery_queue
    self.delivery_runner = delivery_runner
```

- [ ] **Step 2: Add /delivery command**

```python
# picoclaw/sessions/commands.py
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
```

- [ ] **Step 3: Update help text**

Add to _cmd_help output:
```
  /delivery       - Show delivery stats
  /delivery queue - List pending deliveries
  /delivery failed - List failed deliveries
  /delivery clear - Clear failed deliveries
```

- [ ] **Step 4: Commit**

```bash
git add picoclaw/sessions/commands.py
git commit -m "feat(commands): add /delivery slash commands"
```

---

## Task 10: Update .gitignore

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: Add delivery patterns**

```
# .gitignore (append)
.picoclaw/delivery/*.json
.picoclaw/delivery/failed/
.picoclaw/delivery/delivery.jsonl
```

- [ ] **Step 2: Commit**

```bash
git add .gitignore
git commit -m "chore: ignore delivery queue files"
```

---

## Task 11: Final Integration Test

- [ ] **Step 1: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Manual E2E test**

```bash
picoclaw
# Send a message, verify it goes through delivery queue
# Check /delivery stats
# Check .picoclaw/delivery/delivery.jsonl for logs
```

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat(delivery): complete delivery system implementation"
```
