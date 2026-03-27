import time
import json
import logging
import threading
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway
    from .queue import DeliveryQueue

logger = logging.getLogger(__name__)


class DeliveryRunner:
    def __init__(self, queue: "DeliveryQueue", gateway: "Gateway"):
        self.queue = queue
        self.gateway = gateway
        self._stats_lock = threading.Lock()
        self._total_attempted = 0
        self._total_succeeded = 0
        self._total_failed = 0
        self._shutdown = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None:
                return
            self._cleanup_orphans()
            self._shutdown.clear()
            self._idle.clear()
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        self._idle.wait(timeout=10)
        if self._thread:
            self._thread.join(timeout=5)
        with self._start_lock:
            self._thread = None

    def stats(self) -> dict:
        with self._stats_lock:
            return {
                "pending": len(self.queue.load_pending()),
                "attempted": self._total_attempted,
                "succeeded": self._total_succeeded,
                "failed": self._total_failed,
            }

    def _cleanup_orphans(self) -> None:
        now = time.time()
        for tmp in self.queue.queue_dir.glob(".tmp.*"):
            try:
                age = now - tmp.stat().st_mtime
                if age > 30:
                    tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _run_loop(self) -> None:
        try:
            while not self._shutdown.is_set():
                self._process_pending()
                self._shutdown.wait(timeout=1)
        finally:
            self._idle.set()

    def _process_pending(self) -> None:
        pending = self.queue.load_pending()
        now = time.time()
        for entry in pending:
            if entry.next_retry_at > now:
                continue
            self._deliver(entry)

    def _deliver(self, entry) -> None:
        with self._stats_lock:
            self._total_attempted += 1
        channel = self.gateway.get_channel(entry.channel)
        if channel is None:
            logger.warning("Channel '%s' not found, moving delivery %s to failed", entry.channel, entry.id)
            self.queue.move_to_failed(entry.id)
            with self._stats_lock:
                self._total_failed += 1
            return

        start = time.time()
        try:
            channel.send(entry.to, entry.text)
            self.queue.ack(entry.id)
            with self._stats_lock:
                self._total_succeeded += 1
            self._log_delivery(entry, "ok", time.time() - start)
        except Exception as e:
            self.queue.fail(entry.id, str(e))
            with self._stats_lock:
                self._total_failed += 1
            self._log_delivery(entry, "error", time.time() - start, str(e))
            logger.error("Delivery %s failed: %s", entry.id, e)

    def _log_delivery(self, entry, status: str, duration: float, error: str | None = None) -> None:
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
