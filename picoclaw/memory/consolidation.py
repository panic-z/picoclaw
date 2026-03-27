"""Memory consolidation jobs: daily working->episodic and weekly episodic->profile."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Callable

logger = logging.getLogger(__name__)


class MemoryConsolidator:
    """Daily and weekly consolidation jobs for memory promotion."""

    def __init__(
        self,
        memory_store,
        llm_client: Callable[[str], str] | None = None,
    ):
        """
        memory_store: a MemoryStore instance.
        llm_client: optional callable(prompt: str) -> str for LLM-assisted promotion.
            If None, uses heuristic: promote if access_count >= 1 (daily)
            or access_count >= 2 (weekly).
        """
        self._store = memory_store
        self._llm_client = llm_client

    def run_daily(self, agent_id: str | None = None) -> int:
        """
        Promote working memories from today worth keeping to episodic tier.
        Returns count of promoted entries.
        """
        today = datetime.now().strftime("%Y-%m-%d")
        all_entries = self._store._load_all_entries()

        # Only today's working-tier entries
        today_working = [
            e for e in all_entries
            if e.get("tier", "working") == "working"
            and e.get("timestamp", "").startswith(today)
            and (agent_id is None or e.get("agent_id") in (None, agent_id))
        ]

        if not today_working:
            return 0

        if self._llm_client is not None:
            ids_to_promote = self._llm_select_daily(today_working)
        else:
            ids_to_promote = {
                e["id"] for e in today_working
                if self._store._access_counts.get(e["id"], e.get("access_count", 0)) >= 1
            }

        promoted_ids = self._load_promoted_ids()
        promoted = 0
        for entry in today_working:
            if entry["id"] in ids_to_promote and entry["id"] not in promoted_ids:
                self._store.add_episodic(
                    text=entry["text"],
                    source=entry.get("source", "consolidator"),
                    agent_id=entry.get("agent_id"),
                )
                promoted_ids.add(entry["id"])
                promoted += 1

        if promoted:
            self._save_promoted_ids(promoted_ids)

        return promoted

    def run_weekly(self, agent_id: str | None = None) -> int:
        """
        Promote episodic memories to profile tier.
        Returns count promoted.
        """
        episodic_entries = self._store._load_episodic_entries()

        if agent_id is not None:
            episodic_entries = [
                e for e in episodic_entries
                if e.get("agent_id") in (None, agent_id)
            ]

        if not episodic_entries:
            return 0

        if self._llm_client is not None:
            ids_to_promote = self._llm_select_weekly(episodic_entries)
        else:
            ids_to_promote = self._heuristic_weekly(episodic_entries)

        promoted = 0
        for entry in episodic_entries:
            if entry["id"] in ids_to_promote:
                self._store.add_profile(entry["text"])
                promoted += 1

        if self._llm_client is not None and promoted > 0:
            self._dedupe_profile()

        return promoted

    # ── Heuristics ──────────────────────────────────────────────────────────

    def _heuristic_weekly(self, entries: list[dict]) -> set[str]:
        """Promote episodic entries with access_count >= 2."""
        result = set()
        for e in entries:
            count = self._store._access_counts.get(e["id"], e.get("access_count", 0))
            if count >= 2:
                result.add(e["id"])
        return result

    # ── LLM helpers (only called when llm_client is set) ────────────────────

    def _llm_select_daily(self, entries: list[dict]) -> set[str]:
        """Ask LLM which entries are worth keeping; expect JSON array of IDs."""
        summary = "\n".join(
            f'  {{"id": "{e["id"]}", "text": {json.dumps(e["text"])}}}'
            for e in entries
        )
        prompt = (
            "You are a memory curator. "
            "Which of these working memories are worth keeping for next week? "
            "Reply with ONLY a JSON array of IDs, e.g. [\"mem_abc\", \"mem_def\"].\n\n"
            f"Memories:\n[\n{summary}\n]"
        )
        try:
            response = self._llm_client(prompt)
            ids = json.loads(response.strip())
            if isinstance(ids, list):
                return set(ids)
        except Exception as exc:
            logger.warning("LLM daily selection failed, falling back to heuristic: %s", exc)
        # Fallback: heuristic
        return {
            e["id"] for e in entries
            if self._store._access_counts.get(e["id"], e.get("access_count", 0)) >= 1
        }

    def _llm_select_weekly(self, entries: list[dict]) -> set[str]:
        """Ask LLM which episodic entries belong in the profile."""
        summary = "\n".join(
            f'  {{"id": "{e["id"]}", "text": {json.dumps(e["text"])}}}'
            for e in entries
        )
        prompt = (
            "You are a memory curator. "
            "Which of these episodic memories represent stable, long-term user facts "
            "worth adding to the user profile? "
            "Reply with ONLY a JSON array of IDs.\n\n"
            f"Episodic memories:\n[\n{summary}\n]"
        )
        try:
            response = self._llm_client(prompt)
            ids = json.loads(response.strip())
            if isinstance(ids, list):
                return set(ids)
        except Exception as exc:
            logger.warning("LLM weekly selection failed, falling back to heuristic: %s", exc)
        return self._heuristic_weekly(entries)

    def _dedupe_profile(self) -> None:
        """Use LLM to deduplicate PROFILE.md if it's available."""
        if self._llm_client is None:
            return
        content = self._store.load_profile()
        if not content.strip():
            return
        prompt = (
            "Deduplicate this profile, removing redundant bullets. "
            "Return only the cleaned bullet list.\n\n"
            f"{content}"
        )
        try:
            deduped = self._llm_client(prompt)
            if not deduped or not deduped.strip() or "- " not in deduped:
                logger.warning(
                    "LLM deduplication returned empty/invalid output, keeping original PROFILE.md"
                )
                return
            profile_path = self._store.base_dir / "PROFILE.md"
            backup_path = profile_path.with_suffix(".bak")
            if profile_path.exists():
                backup_path.write_text(profile_path.read_text(encoding="utf-8"), encoding="utf-8")
            with open(profile_path, "w", encoding="utf-8") as f:
                f.write(deduped.strip() + "\n")
        except Exception as exc:
            logger.warning("LLM dedup failed: %s", exc)

    def _load_promoted_ids(self) -> set:
        path = self._store.base_dir / "memory" / ".promoted_ids.json"
        if path.exists():
            try:
                return set(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                return set()
        return set()

    def _save_promoted_ids(self, ids: set) -> None:
        import os
        path = self._store.base_dir / "memory" / ".promoted_ids.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(ids)), encoding="utf-8")
        os.replace(str(tmp), str(path))
