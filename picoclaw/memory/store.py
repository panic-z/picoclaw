import json
import logging
import math
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from picoclaw.memory.search import TFIDFSearch

logger = logging.getLogger(__name__)


@dataclass
class MemoryResult:
    id: str
    text: str
    score: float
    source: str
    timestamp: datetime
    agent_id: str | None
    tier: str = "working"
    access_count: int = 0


class MemoryStore:
    """Hierarchical memory storage with TF-IDF search and layered tiers."""

    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self._search = TFIDFSearch()
        # In-memory access count cache: mem_id -> count
        self._access_counts: dict[str, int] = {}

    def _daily_file(self, date: datetime | None = None) -> Path:
        d = date or datetime.now()
        path = self.base_dir / "memory" / "daily" / f"{d.strftime('%Y-%m-%d')}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _episodic_file(self, date: datetime | None = None) -> Path:
        d = date or datetime.now()
        week_str = d.strftime("%G-W%V")
        path = self.base_dir / "memory" / "episodic" / f"{week_str}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _load_all_entries(self) -> list[dict]:
        """Load all JSONL entries from all daily files, newest file first."""
        daily_dir = self.base_dir / "memory" / "daily"
        if not daily_dir.exists():
            return []

        entries = []
        for path in sorted(daily_dir.glob("*.jsonl"), reverse=True):
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line:
                        entry = json.loads(line)
                        entry["_file"] = str(path)
                        entry.setdefault("tier", "working")
                        entry.setdefault("access_count", 0)
                        # Overlay in-memory access count if higher
                        mem_id = entry.get("id", "")
                        if mem_id in self._access_counts:
                            entry["access_count"] = self._access_counts[mem_id]
                        entries.append(entry)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("Failed to read %s: %s", path, e)
        return entries

    def _load_episodic_entries(self) -> list[dict]:
        """Load all JSONL entries from the episodic folder."""
        episodic_dir = self.base_dir / "memory" / "episodic"
        if not episodic_dir.exists():
            return []

        entries = []
        for path in sorted(episodic_dir.glob("*.jsonl"), reverse=True):
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line:
                        entry = json.loads(line)
                        entry["_file"] = str(path)
                        entry.setdefault("tier", "episodic")
                        entry.setdefault("access_count", 0)
                        mem_id = entry.get("id", "")
                        if mem_id in self._access_counts:
                            entry["access_count"] = self._access_counts[mem_id]
                        entries.append(entry)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("Failed to read episodic %s: %s", path, e)
        return entries

    def _mark_accessed(self, memory_id: str) -> None:
        """Increment in-memory access count for a memory (lazy; no file rewrite)."""
        self._access_counts[memory_id] = self._access_counts.get(memory_id, 0) + 1

    def add(
        self,
        text: str,
        source: str = "user",
        agent_id: str | None = None,
        tier: str = "working",
    ) -> str:
        """Add memory, routing episodic and profile tiers to dedicated stores."""
        if tier == "episodic":
            return self.add_episodic(text, source=source, agent_id=agent_id)
        if tier == "profile":
            self.add_profile(text)
            return f"profile_{uuid.uuid4().hex[:8]}"
        mem_id = f"mem_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": mem_id,
            "timestamp": datetime.now().isoformat(),
            "text": text,
            "source": source,
            "agent_id": agent_id,
            "tier": "working",
            "access_count": 0,
            "last_accessed": time.time(),
        }
        daily_file = self._daily_file()

        # Atomic append: write to temp file, then append
        tmp_path = daily_file.parent / f".tmp.{os.getpid()}.{mem_id}.jsonl"
        line = json.dumps(entry) + "\n"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())

            with open(daily_file, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

        return mem_id

    def add_episodic(
        self,
        text: str,
        source: str = "user",
        agent_id: str | None = None,
    ) -> str:
        """Add memory to the current ISO-week episodic JSONL file."""
        mem_id = f"mem_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": mem_id,
            "timestamp": datetime.now().isoformat(),
            "text": text,
            "source": source,
            "agent_id": agent_id,
            "tier": "episodic",
            "access_count": 0,
            "last_accessed": time.time(),
        }
        episodic_file = self._episodic_file()
        line = json.dumps(entry) + "\n"
        tmp_path = episodic_file.parent / f".tmp.{os.getpid()}.{mem_id}.jsonl"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
            with open(episodic_file, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return mem_id

    def add_profile(self, text: str) -> None:
        """Append a markdown bullet to PROFILE.md."""
        profile_path = self.base_dir / "PROFILE.md"
        bullet = f"- {text}\n"
        with open(profile_path, "a", encoding="utf-8") as f:
            f.write(bullet)
            f.flush()
            os.fsync(f.fileno())

    def load_profile(self) -> str:
        """Return contents of PROFILE.md, or empty string if absent."""
        profile_path = self.base_dir / "PROFILE.md"
        if profile_path.exists():
            try:
                return profile_path.read_text(encoding="utf-8")
            except OSError:
                pass
        return ""

    def delete(self, memory_id: str) -> bool:
        """Delete memory by ID. Rewrites the JSONL file without the entry."""
        daily_dir = self.base_dir / "memory" / "daily"
        if not daily_dir.exists():
            return False

        for path in sorted(daily_dir.glob("*.jsonl"), reverse=True):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
                new_lines = []
                found = False
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    entry = json.loads(line)
                    if entry.get("id") == memory_id:
                        found = True
                    else:
                        new_lines.append(line)
                if found:
                    tmp_path = path.parent / f".tmp.{os.getpid()}.{path.name}"
                    content = "\n".join(new_lines) + ("\n" if new_lines else "")
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        f.write(content)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(str(tmp_path), str(path))
                    return True
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("Failed to process %s: %s", path, e)
        return False

    def _filter_entries(self, entries: list[dict], agent_id: str | None) -> list[dict]:
        """Include global (agent_id=None) plus agent-specific entries."""
        if agent_id is None:
            return [e for e in entries if e.get("agent_id") is None]
        return [e for e in entries if e.get("agent_id") in (None, agent_id)]

    def search(
        self,
        query: str,
        agent_id: str | None = None,
        top_k: int = 5,
        decay_rate: float = 0.01,
    ) -> list[MemoryResult]:
        """Search memories with TF-IDF + time decay + MMR across daily and episodic."""
        daily_entries = self._filter_entries(self._load_all_entries(), agent_id)
        episodic_entries = self._filter_entries(self._load_episodic_entries(), agent_id)
        entries = daily_entries + episodic_entries
        if not entries:
            return []

        documents = [e["text"] for e in entries]
        raw_results = self._search.search(query, documents, top_k=top_k * 2)

        # Apply time decay (episodic tier decays slower)
        now = datetime.now()
        decayed = []
        for idx, score in raw_results:
            try:
                ts = datetime.fromisoformat(entries[idx]["timestamp"])
            except (KeyError, ValueError):
                ts = now
            age_days = (now - ts).total_seconds() / 86400
            tier = entries[idx].get("tier", "working")
            effective_decay = decay_rate * 0.5 if tier == "episodic" else decay_rate
            decayed_score = score * math.exp(-effective_decay * age_days)
            decayed.append((idx, decayed_score))

        decayed.sort(key=lambda x: x[1], reverse=True)

        # MMR re-rank
        reranked = self._search.mmr_rerank(decayed, documents, lambda_=0.7, top_k=top_k)

        results = []
        for idx, score in reranked:
            e = entries[idx]
            try:
                ts = datetime.fromisoformat(e["timestamp"])
            except (KeyError, ValueError):
                ts = now
            mem_id = e["id"]
            # Increment access count (in-memory lazy tracking)
            self._mark_accessed(mem_id)
            results.append(MemoryResult(
                id=mem_id,
                text=e["text"],
                score=score,
                source=e.get("source", "user"),
                timestamp=ts,
                agent_id=e.get("agent_id"),
                tier=e.get("tier", "working"),
                access_count=self._access_counts.get(mem_id, 0),
            ))
        return results

    def list_recent(
        self,
        agent_id: str | None = None,
        limit: int = 10,
    ) -> list[MemoryResult]:
        """List most recent memories (newest first), from daily files only."""
        entries = self._filter_entries(self._load_all_entries(), agent_id)

        def parse_ts(e):
            try:
                return datetime.fromisoformat(e["timestamp"])
            except (KeyError, ValueError):
                return datetime.min

        entries.sort(key=parse_ts, reverse=True)
        results = []
        for e in entries[:limit]:
            ts = parse_ts(e)
            results.append(MemoryResult(
                id=e["id"],
                text=e["text"],
                score=1.0,
                source=e.get("source", "user"),
                timestamp=ts,
                agent_id=e.get("agent_id"),
                tier=e.get("tier", "working"),
                access_count=self._access_counts.get(e["id"], e.get("access_count", 0)),
            ))
        return results

    def load_evergreen(self, agent_id: str | None = None) -> str:
        """Load MEMORY.md content with agent-specific override."""
        if agent_id:
            agent_path = self.base_dir / "agents" / agent_id / "MEMORY.md"
            if agent_path.exists():
                try:
                    return agent_path.read_text(encoding="utf-8")
                except OSError:
                    pass
        path = self.base_dir / "MEMORY.md"
        if path.exists():
            try:
                return path.read_text(encoding="utf-8")
            except OSError:
                pass
        return ""
