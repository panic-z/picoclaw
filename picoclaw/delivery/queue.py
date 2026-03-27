import json
import logging
import os
import random
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path


logger = logging.getLogger(__name__)

BACKOFF_MS = [5_000, 25_000, 120_000, 600_000]
MAX_RETRIES = 5


def compute_backoff_ms(retry_count: int) -> int:
    if retry_count <= 0:
        return 0
    idx = min(retry_count - 1, len(BACKOFF_MS) - 1)
    base = BACKOFF_MS[idx]
    jitter = random.randint(-base // 5, base // 5)
    return max(0, base + jitter)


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

    def ack(self, delivery_id: str) -> None:
        path = self.queue_dir / f"{delivery_id}.json"
        if path.exists():
            path.unlink()

    def _read_entry(self, delivery_id: str) -> QueuedDelivery:
        path = self.queue_dir / f"{delivery_id}.json"
        with open(path, encoding="utf-8") as f:
            return QueuedDelivery.from_dict(json.load(f))

    def fail(self, delivery_id: str, error: str) -> None:
        try:
            entry = self._read_entry(delivery_id)
        except (FileNotFoundError, json.JSONDecodeError, KeyError) as e:
            logger.warning("Cannot fail delivery %s: %s", delivery_id, e)
            return
        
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
            except json.JSONDecodeError as e:
                logger.warning("Corrupted delivery file %s: %s", path, e)
                self._move_to_corrupted(path)
            except KeyError as e:
                logger.warning("Invalid delivery file %s: missing key %s", path, e)
                self._move_to_corrupted(path)
            except OSError as e:
                logger.warning("Failed to read delivery file %s: %s", path, e)
        return entries

    def _move_to_corrupted(self, path: Path) -> None:
        corrupted_dir = self.queue_dir / "corrupted"
        corrupted_dir.mkdir(exist_ok=True)
        dst = corrupted_dir / path.name
        try:
            os.replace(str(path), str(dst))
            logger.info("Moved corrupted file to %s", dst)
        except OSError as e:
            logger.error("Failed to move corrupted file %s: %s", path, e)
