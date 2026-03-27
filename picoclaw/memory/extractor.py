from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.core.providers.base import BaseProvider
    from picoclaw.memory.store import MemoryStore

from picoclaw.core.message import Message as _LLMMessage
from picoclaw.memory.search import TFIDFSearch

logger = logging.getLogger(__name__)


class MemoryProviderAdapter:
    """Adapts a concrete LLMProvider (which expects Message objects and tools=[])
    to the simple dict-based interface expected by MemoryExtractor.chat().
    """

    def __init__(self, llm_provider) -> None:
        self._llm = llm_provider

    def chat(self, messages: list[dict], model: str | None = None) -> object:
        converted = [
            _LLMMessage(role=m["role"], content=m.get("content", ""))
            for m in messages
        ]
        return self._llm.chat(converted, tools=[])


_SYSTEM_PROMPT = """\
You are a memory extraction assistant. Extract facts about the user \
from the conversation exchange below that are worth remembering long-term.

Categories to capture:
- Personal details (name, location, job, timezone, language, demographics)
- Preferences (likes/dislikes, communication style, tool or tech choices)
- Ongoing projects or goals the user mentions
- Corrections the user made to previously wrong information

Rules:
- Return ONLY a JSON array of short, atomic, self-contained strings.
- Each fact must make sense without any surrounding context.
- Return [] if nothing is worth remembering.
- Do NOT include transient remarks, pleasantries, or small talk.\
"""


class MemoryExtractor:
    """Extract memorable facts from a conversation turn and save to MemoryStore.

    Runs the extraction LLM call synchronously; callers are responsible for
    dispatching to a background lane so the user response path is not blocked.
    """

    def __init__(
        self,
        provider: "BaseProvider",
        memory_store: "MemoryStore",
        dedup_threshold: float = 0.85,
    ) -> None:
        self._provider = provider
        self._memory_store = memory_store
        self._dedup_threshold = dedup_threshold
        self._search = TFIDFSearch()

    def extract_and_save(
        self,
        user_message: str,
        agent_response: str,
        agent_id: str,
    ) -> list[str]:
        """Extract facts from a turn and persist non-duplicate ones.

        Returns the list of fact strings that were actually saved.
        Returns [] on any error (errors are logged, never raised).
        """
        try:
            return self._extract_and_save(user_message, agent_response, agent_id)
        except Exception as exc:
            logger.warning("Auto memory extraction failed: %s", exc)
            return []

    def _extract_and_save(
        self,
        user_message: str,
        agent_response: str,
        agent_id: str,
    ) -> list[str]:
        user_turn = f"User: {user_message}\nAssistant: {agent_response}"
        kwargs: dict = dict(
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_turn},
            ]
        )

        response = self._provider.chat(**kwargs)
        raw = (response.content or "").strip()

        # Strip optional markdown code fences that LLMs sometimes add
        if raw.startswith("```"):
            raw = re.sub(r'^```[a-z]*\n?', '', raw)
            raw = raw.rstrip('`\n').strip()

        try:
            candidates: list[str] = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            if raw:
                logger.debug("Memory extractor got non-JSON response: %s", raw[:120])
            return []

        if not isinstance(candidates, list):
            return []

        candidates = [c for c in candidates if isinstance(c, str) and c.strip()]
        if not candidates:
            return []

        existing = self._memory_store.list_recent(agent_id=agent_id, limit=500)
        # Dedup window: check against the 500 most recent memories.
        # Facts beyond this window are not checked — acceptable tradeoff for performance.
        existing_texts = [m.text for m in existing]

        saved: list[str] = []
        for candidate in candidates:
            if self._is_duplicate(candidate, existing_texts):
                logger.debug("Skipping duplicate fact: %s", candidate[:80])
                continue
            self._memory_store.add(candidate.strip(), source="auto", agent_id=agent_id)
            existing_texts.append(candidate.strip())  # include in future dedup checks this turn
            saved.append(candidate)

        if saved:
            logger.debug("Auto-saved %d fact(s) for agent=%s", len(saved), agent_id)
        return saved

    def _is_duplicate(self, candidate: str, existing_texts: list[str]) -> bool:
        """Return True if candidate is semantically similar to any existing memory."""
        if not existing_texts:
            return False

        corpus_raw = existing_texts + [candidate]
        tokenized_corpus = [self._search.tokenize(t) for t in corpus_raw]
        candidate_tokens = tokenized_corpus[-1]
        if not candidate_tokens:
            return False

        candidate_vec = self._search.compute_tfidf(candidate_tokens, tokenized_corpus)
        existing_vecs = [
            self._search.compute_tfidf(tokens, tokenized_corpus)
            for tokens in tokenized_corpus[:-1]
        ]
        return any(
            self._search.cosine_similarity(candidate_vec, ev) >= self._dedup_threshold
            for ev in existing_vecs
            if ev
        )
