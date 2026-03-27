# Delivery System Design

Crash-safe, retry-capable message delivery with disk persistence. Based on [claw0 s08_delivery](https://github.com/shareAI-lab/claw0/blob/main/sessions/en/s08_delivery.md).

## Requirements

- **Crash safety**: Messages survive process crashes and are delivered on restart
- **Retry on failure**: Automatic retries with exponential backoff for transient failures
- **Observability**: Log all delivery attempts for debugging/auditing
- **All channels**: CLI, Feishu, and future channels use the delivery queue
- **Smart chunking**: Split long messages respecting paragraph boundaries and code fences

## Architecture

```
    Agent Reply / Heartbeat / Cron
              │
        chunk_message()          ← split by platform limits
              │                    (feishu=30000, cli=unlimited)
              ▼
        DeliveryQueue.enqueue()
          1. Generate unique ID
          2. Write to .tmp.{pid}.{id}.json
          3. fsync()
          4. os.replace() to {id}.json    ← WRITE-AHEAD
              │
              ▼
        DeliveryRunner (background thread, 1s scan)
              │
        channel.send(to, text)
           /          \
        success      failure
          │              │
        ack()         fail()
        (delete       (retry_count++, compute backoff,
         .json)        update .json on disk)
                         │
                    retry_count >= 5?
                      │yes
                    move to failed/
```

Gateway no longer calls `channel.send()` directly. Instead:
1. Gateway calls `delivery_queue.enqueue(channel, to, text)`
2. DeliveryRunner picks it up and calls `channel.send()`
3. On success → delete queue file
4. On failure → retry with exponential backoff

### File Structure

```
.picoclaw/
└── delivery/
    ├── a1b2c3d4e5f6.json      # pending
    ├── .tmp.12345.x9y8z7.json # temp (atomic write in progress)
    ├── delivery.jsonl         # delivery log
    └── failed/
        └── old123456.json     # exceeded 5 retries
```

## Data Structures

### QueuedDelivery

```python
@dataclass
class QueuedDelivery:
    id: str                    # unique 12-char hex
    channel: str               # "cli", "feishu", etc.
    to: str                    # peer_id / chat_id
    text: str                  # message content (already chunked)
    enqueued_at: float         # timestamp
    next_retry_at: float       # 0 = ready now
    retry_count: int = 0
    last_error: str | None = None
```

### JSON on Disk

```json
{
  "id": "a1b2c3d4e5f6",
  "channel": "feishu",
  "to": "oc_abc123",
  "text": "Hello from picoclaw!",
  "enqueued_at": 1711234567.123,
  "next_retry_at": 0.0,
  "retry_count": 0,
  "last_error": null
}
```

### Backoff Schedule

| Retry # | Delay | With ±20% jitter |
|---------|-------|------------------|
| 1 | 5s | 4-6s |
| 2 | 25s | 20-30s |
| 3 | 2min | 96-144s |
| 4 | 10min | 8-12min |
| 5+ | Give up | Move to `failed/` |

```python
BACKOFF_MS = [5_000, 25_000, 120_000, 600_000]
MAX_RETRIES = 5

def compute_backoff_ms(retry_count: int) -> int:
    if retry_count <= 0:
        return 0
    idx = min(retry_count - 1, len(BACKOFF_MS) - 1)
    base = BACKOFF_MS[idx]
    jitter = random.randint(-base // 5, base // 5)  # ±20%
    return max(0, base + jitter)
```

## Core Components

### DeliveryQueue

Handles persistence with atomic writes.

```python
class DeliveryQueue:
    def __init__(self, queue_dir: Path):
        self.queue_dir = queue_dir
        self.failed_dir = queue_dir / "failed"
    
    def enqueue(self, channel: str, to: str, text: str) -> str
    def ack(self, delivery_id: str) -> None
    def fail(self, delivery_id: str, error: str) -> None
    def load_pending(self) -> list[QueuedDelivery]
    def move_to_failed(self, delivery_id: str) -> None
```

**Atomic write guarantee:**
1. Write to `.tmp.{pid}.{id}.json`
2. `fsync()` — data is on disk
3. `os.replace()` — atomic rename (POSIX guarantee)

```python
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

### DeliveryRunner

Background thread that processes the queue.

```python
class DeliveryRunner:
    def __init__(self, queue: DeliveryQueue, gateway: Gateway):
        self.queue = queue
        self.gateway = gateway
        self.total_attempted = 0
        self.total_succeeded = 0
        self.total_failed = 0
    
    def start(self) -> None      # recovery scan + start thread
    def stop(self) -> None
    def stats(self) -> dict
```

**Loop behavior:**
- Scan every 1 second
- Skip entries where `next_retry_at > now`
- On success: `queue.ack(id)`
- On failure: `queue.fail(id, error)`

**Recovery on startup:**
1. Scan `queue_dir` for `*.json` files (excluding `.tmp.*`)
2. Clean up orphaned `.tmp.*` files (from crashed writes)
3. Process all pending entries immediately

### chunk_message()

Splits text respecting paragraph boundaries and code fences.

```python
def chunk_message(text: str, max_len: int) -> list[str]:
    """Split text respecting paragraph boundaries and code fences.
    
    Args:
        text: Message to split
        max_len: Maximum length per chunk (0 = no limit)
    
    Returns:
        List of chunks, each <= max_len
    """
```

**Platform limits:**

| Channel | max_message_length |
|---------|-------------------|
| CLI | 0 (unlimited) |
| Feishu | 30,000 |
| Telegram | 4,096 |
| Discord | 2,000 |

**Chunking rules:**
1. If `max_len == 0` or `len(text) <= max_len`, return `[text]`
2. Try to split at paragraph boundaries (`\n\n`)
3. Never split inside code fences (``` blocks)
4. If a code block exceeds `max_len`, split at line boundaries within the block
5. Fall back to character split if no better boundary found

## Integration Points

### Gateway Changes

Current:
```python
await loop.run_in_executor(None, channel.send, peer_id, response)
```

New:
```python
for chunk in chunk_message(response, channel.max_message_length):
    self._delivery_queue.enqueue(channel.name, peer_id, chunk)
```

### Channel Base Class

Add `max_message_length` property:

```python
class Channel(ABC):
    name: str = "unknown"
    max_message_length: int = 0  # 0 = unlimited
```

### Heartbeat/Cron Changes

Replace direct `channel.send()` with queue:

```python
# heartbeat.py
self._delivery_queue.enqueue(self.channel, "system", content)

# cron.py  
self._delivery_queue.enqueue("cron", "system", response)
```

### CLI main.py

Initialize and wire up:

```python
delivery_queue = DeliveryQueue(Path(".picoclaw/delivery"))
delivery_runner = DeliveryRunner(delivery_queue, gateway)

gateway.set_delivery_queue(delivery_queue)
heartbeat_service = HeartbeatService(..., delivery_queue=delivery_queue)
cron_service = CronService(..., delivery_queue=delivery_queue)

delivery_runner.start()
# ... on shutdown ...
delivery_runner.stop()
```

## Observability

### Delivery Log

Every delivery attempt logged to `.picoclaw/delivery/delivery.jsonl`:

```json
{"id": "a1b2c3", "channel": "feishu", "to": "oc_abc", "status": "ok", "duration": 0.234, "timestamp": "2026-03-24T10:00:00"}
{"id": "x9y8z7", "channel": "feishu", "to": "oc_xyz", "status": "error", "error": "timeout", "retry": 1, "timestamp": "2026-03-24T10:00:05"}
```

### Slash Commands

| Command | Description |
|---------|-------------|
| `/delivery` | Show delivery stats (pending, succeeded, failed) |
| `/delivery queue` | List pending deliveries |
| `/delivery failed` | List failed deliveries |
| `/delivery retry <id>` | Manually retry a failed delivery |
| `/delivery clear` | Clear failed directory |

## File Structure

### New Files

```
picoclaw/
└── delivery/
    ├── __init__.py          # exports DeliveryQueue, DeliveryRunner, chunk_message
    ├── queue.py             # DeliveryQueue, QueuedDelivery
    ├── runner.py            # DeliveryRunner
    └── chunking.py          # chunk_message()

tests/
├── test_delivery.py         # queue unit tests
├── test_chunking.py         # chunking unit tests
└── test_delivery_integration.py  # end-to-end delivery tests
```

### Modified Files

| File | Changes |
|------|---------|
| `picoclaw/channels/base.py` | Add `max_message_length` property |
| `picoclaw/channels/cli.py` | Set `max_message_length = 0` |
| `picoclaw/channels/feishu.py` | Set `max_message_length = 30000` |
| `picoclaw/gateway/server.py` | Use delivery queue instead of direct send |
| `picoclaw/scheduling/heartbeat.py` | Use delivery queue |
| `picoclaw/scheduling/cron.py` | Use delivery queue |
| `picoclaw/sessions/commands.py` | Add `/delivery` commands |
| `picoclaw/cli/main.py` | Initialize and wire up delivery system |
| `.gitignore` | Add `.picoclaw/delivery/` patterns |

## Testing Strategy

### Unit Tests (test_delivery.py)

| Test | Description |
|------|-------------|
| `test_atomic_write_survives_crash` | Verify tmp+fsync+replace pattern |
| `test_enqueue_creates_file` | File exists after enqueue |
| `test_ack_deletes_file` | File removed after ack |
| `test_fail_increments_retry` | retry_count increases, backoff computed |
| `test_fail_moves_to_failed_after_max` | 5th failure → `failed/` dir |
| `test_load_pending_skips_tmp_files` | `.tmp.*` files ignored |
| `test_backoff_with_jitter` | Verify ±20% jitter range |

### Unit Tests (test_chunking.py)

| Test | Description |
|------|-------------|
| `test_chunk_short_message` | No split needed |
| `test_chunk_at_paragraph` | Splits at `\n\n` boundary |
| `test_chunk_preserves_code_fence` | Doesn't break inside ``` blocks |
| `test_chunk_long_code_block` | Handles code block > max_len |

### Integration Tests (test_delivery_integration.py)

| Test | Description |
|------|-------------|
| `test_gateway_enqueues_response` | Gateway uses queue instead of direct send |
| `test_runner_delivers_pending` | Runner picks up and delivers |
| `test_runner_retries_on_failure` | Mock channel.send failure → retry |
| `test_recovery_on_startup` | Pending files processed after restart |
| `test_heartbeat_uses_queue` | Heartbeat output goes through queue |
| `test_cron_uses_queue` | Cron output goes through queue |
