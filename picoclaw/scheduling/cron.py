import json
import time
import threading
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from croniter import croniter

from picoclaw.channels.base import InboundMessage

if TYPE_CHECKING:
    from picoclaw.core.config import Config
    from picoclaw.gateway.server import Gateway
    from picoclaw.concurrency import CommandQueue

logger = logging.getLogger(__name__)


@dataclass
class CronJob:
    id: str
    name: str
    enabled: bool
    schedule_kind: str
    schedule_config: dict
    payload: dict
    source: str = "user"
    consecutive_errors: int = 0
    next_run: float = 0.0


class CronService:
    def __init__(
        self,
        command_queue: "CommandQueue",
        gateway: "Gateway",
        config: "Config",
        cron_path: Path = Path(".picoclaw/cron.yaml"),
        delivery_queue=None,
    ):
        self.command_queue = command_queue
        self.gateway = gateway
        self.config = config
        self.cron_path = cron_path
        self._delivery_queue = delivery_queue

        self._jobs_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._jobs: dict[str, CronJob] = {}
        self._running_jobs: set[str] = set()
        self._shutdown = threading.Event()
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._anchor = time.time()
        # Callback jobs: name -> {"expr": str, "callback": callable, "next_run": float}
        self._callback_jobs: dict[str, dict] = {}

    def _compute_next(self, job: CronJob, now: float) -> float:
        cfg = job.schedule_config

        if job.schedule_kind == "at":
            ts = datetime.fromisoformat(cfg["at"]).timestamp()
            return ts if ts > now else 0.0

        if job.schedule_kind == "every":
            every = cfg.get("every_seconds", 3600)
            steps = int((now - self._anchor) / every) + 1
            return self._anchor + steps * every

        if job.schedule_kind == "cron":
            expr = cfg["expr"]
            return croniter(expr, datetime.fromtimestamp(now)).get_next(datetime).timestamp()

        return 0.0

    def load_jobs(self) -> None:
        if not self.cron_path.exists():
            logger.info("No cron file at %s", self.cron_path)
            return

        with open(self.cron_path) as f:
            data = yaml.safe_load(f)

        if not data or "jobs" not in data:
            return

        with self._jobs_lock:
            for job_data in data["jobs"]:
                schedule = job_data.get("schedule", {})
                job = CronJob(
                    id=job_data["id"],
                    name=job_data.get("name", job_data["id"]),
                    enabled=job_data.get("enabled", True),
                    schedule_kind=schedule.get("kind", "every"),
                    schedule_config={k: v for k, v in schedule.items() if k != "kind"},
                    payload=job_data.get("payload", {}),
                    source=job_data.get("source", "user"),
                    consecutive_errors=self._jobs[job_data["id"]].consecutive_errors
                    if job_data["id"] in self._jobs
                    else 0,
                )
                job.next_run = self._compute_next(job, time.time())
                self._jobs[job.id] = job

    def _run_job(self, job: CronJob) -> None:
        from picoclaw.concurrency import LANE_CRON

        with self._jobs_lock:
            if job.id in self._running_jobs:
                return
            self._running_jobs.add(job.id)
            job_id = job.id
            job_schedule_kind = job.schedule_kind
            job_payload = dict(job.payload)

        def do_job():
            start_time = time.time()
            try:
                message = InboundMessage(
                    text=job_payload.get("message", ""),
                    sender_id="system",
                    channel="cron",
                    account_id="system",
                    peer_id="system",
                    raw={"job_id": job_id, "agent_id": job_payload.get("agent_id", "default")},
                )

                response = self.gateway._router.route(message)

                if self._delivery_queue and response:
                    output_channel_name = self.gateway._output_channel
                    self._delivery_queue.enqueue(output_channel_name, "system", response)
                elif response:
                    output_channel = self.gateway.get_channel(self.gateway._output_channel)
                    if output_channel:
                        output_channel.send("system", response)

                duration = time.time() - start_time
                with self._jobs_lock:
                    if job_id in self._jobs:
                        self._jobs[job_id].consecutive_errors = 0
                        if job_schedule_kind == "at":
                            self._jobs[job_id].enabled = False
                        else:
                            self._jobs[job_id].next_run = self._compute_next(self._jobs[job_id], time.time())
                self._log_run(job_id, "ok", duration=duration)

            except Exception as e:
                duration = time.time() - start_time
                with self._jobs_lock:
                    if job_id in self._jobs:
                        self._jobs[job_id].consecutive_errors += 1
                        if self._jobs[job_id].consecutive_errors >= 5:
                            self._jobs[job_id].enabled = False
                            logger.warning("Cron job %s auto-disabled after 5 consecutive errors", job_id)
                self._log_run(job_id, "error", duration=duration, error=str(e))
                logger.error("Cron job %s failed: %s", job_id, e)
            finally:
                with self._jobs_lock:
                    self._running_jobs.discard(job_id)

        self.command_queue.enqueue(LANE_CRON, do_job)

    def _log_run(self, job_id: str, status: str, duration: float = 0.0, error: str | None = None) -> None:
        log_path = self.cron_path.parent / "cron-runs.jsonl"
        entry = {
            "job_id": job_id,
            "timestamp": datetime.now().isoformat(),
            "status": status,
            "duration": round(duration, 3),
        }
        if error:
            entry["error"] = error
        try:
            with open(log_path, "a") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            logger.warning("Failed to log cron run: %s", e)

    def get_jobs(self) -> list[CronJob]:
        with self._jobs_lock:
            return list(self._jobs.values())

    def get_job(self, job_id: str) -> CronJob | None:
        with self._jobs_lock:
            return self._jobs.get(job_id)

    def enable_job(self, job_id: str) -> bool:
        with self._jobs_lock:
            if job_id not in self._jobs:
                return False
            self._jobs[job_id].enabled = True
            self._jobs[job_id].consecutive_errors = 0
            self._jobs[job_id].next_run = self._compute_next(self._jobs[job_id], time.time())
        self._save_jobs()
        return True

    def disable_job(self, job_id: str) -> bool:
        with self._jobs_lock:
            if job_id not in self._jobs:
                return False
            self._jobs[job_id].enabled = False
        self._save_jobs()
        return True

    def add_job(self, job_dict: dict) -> CronJob:
        """Create a new cron job and persist to YAML."""
        import secrets
        import re as _re
        name = job_dict["name"]
        # Sanitize: lowercase, replace non-alphanumeric chars with '-', strip leading/trailing dashes
        slug = _re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20]
        if not slug:
            slug = "job"
        hash_suffix = secrets.token_hex(2)
        job_id = f"agent-{slug}-{hash_suffix}"

        job = CronJob(
            id=job_id,
            name=name,
            enabled=True,
            schedule_kind=job_dict["schedule_kind"],
            schedule_config=job_dict["schedule_config"],
            payload=job_dict.get("payload", {}),
            source=job_dict.get("source", "user"),
        )

        with self._jobs_lock:
            job.next_run = self._compute_next(job, time.time())
            self._jobs[job.id] = job
        self._save_jobs()
        return job

    _MUTABLE_JOB_FIELDS = {"name", "schedule_kind", "schedule_config", "payload"}

    def update_job(self, job_id: str, **fields) -> CronJob:
        """Update fields on an existing job and persist.

        Only fields in _MUTABLE_JOB_FIELDS can be updated.
        """
        with self._jobs_lock:
            if job_id not in self._jobs:
                raise KeyError(f"Job not found: {job_id}")
            job = self._jobs[job_id]
            for key, value in fields.items():
                if key in self._MUTABLE_JOB_FIELDS:
                    setattr(job, key, value)
            job.next_run = self._compute_next(job, time.time())
        self._save_jobs()
        return job

    def remove_job(self, job_id: str) -> bool:
        """Remove a job and persist."""
        with self._jobs_lock:
            if job_id not in self._jobs:
                return False
            del self._jobs[job_id]
        self._save_jobs()
        return True

    def count_agent_jobs(self) -> int:
        """Count jobs with source='agent'."""
        with self._jobs_lock:
            return sum(1 for j in self._jobs.values() if j.source == "agent")

    def _save_jobs(self) -> None:
        """Serialize all jobs to cron.yaml atomically."""
        with self._jobs_lock:
            jobs_list = []
            for job in self._jobs.values():
                entry = {
                    "id": job.id,
                    "name": job.name,
                    "enabled": job.enabled,
                    "source": job.source,
                    "schedule": {"kind": job.schedule_kind, **job.schedule_config},
                    "payload": job.payload,
                }
                jobs_list.append(entry)

        self.cron_path.parent.mkdir(parents=True, exist_ok=True)
        with self._save_lock:
            tmp_path = self.cron_path.with_suffix(".tmp")
            with open(tmp_path, "w") as f:
                yaml.dump({"jobs": jobs_list}, f, default_flow_style=False)
            tmp_path.replace(self.cron_path)

    def _tick(self) -> None:
        now = time.time()
        with self._jobs_lock:
            jobs_snapshot = list(self._jobs.values())
        for job in jobs_snapshot:
            if not job.enabled:
                continue
            if job.next_run <= 0:
                continue
            if now >= job.next_run:
                self._run_job(job)

        # Fire in-process callback jobs
        with self._jobs_lock:
            callback_snapshot = list(self._callback_jobs.items())
        for name, info in callback_snapshot:
            if now >= info["next_run"]:
                def _fire_callback(cb_name: str, cb) -> None:
                    try:
                        cb()
                    except Exception:
                        logger.exception("Callback job '%s' failed", cb_name)

                if self.command_queue:
                    from picoclaw.concurrency import LANE_CRON
                    cb_name, cb = name, info["callback"]
                    self.command_queue.enqueue(LANE_CRON, lambda n=cb_name, c=cb: _fire_callback(n, c))
                else:
                    _fire_callback(name, info["callback"])

                try:
                    from croniter import croniter as _ci
                    next_run = _ci(info["expr"], now).get_next(float)
                    with self._jobs_lock:
                        if name in self._callback_jobs:
                            self._callback_jobs[name]["next_run"] = next_run
                except Exception:
                    logger.exception("Failed to compute next_run for callback job '%s'", name)

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None:
                return
            self.load_jobs()
            self._shutdown.clear()
            self._thread = threading.Thread(target=self._tick_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._shutdown.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._start_lock:
            self._thread = None

    def _tick_loop(self) -> None:
        while not self._shutdown.is_set():
            self._tick()
            self._shutdown.wait(timeout=1)

    def reload(self) -> None:
        self.load_jobs()

    def register_callback_job(self, name: str, schedule: str, callback) -> None:
        """Register an in-process Python callable to run on a cron schedule.

        Args:
            name: Unique job name.
            schedule: Cron expression (e.g. "55 23 * * *").
            callback: Zero-argument callable invoked in the tick loop thread.
        """
        from croniter import croniter as _croniter  # already imported at module level; re-use
        now = time.time()
        next_run = _croniter(schedule, datetime.fromtimestamp(now)).get_next(datetime).timestamp()
        with self._jobs_lock:
            self._callback_jobs[name] = {
                "expr": schedule,
                "callback": callback,
                "next_run": next_run,
            }
