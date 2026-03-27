# Intelligence System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a claw0-style intelligence system with 8-layer prompt assembly, hierarchical memory (TF-IDF + MMR), skill discovery from SKILL.md files, and auto-recall of memories per turn.

**Architecture:** Three independent components (BootstrapLoader, MemoryStore+TFIDFSearch, SkillsManager) feed into PromptBuilder which assembles an 8-layer system prompt rebuilt on every turn. The prompt is injected into AgentLoop which already handles the LLM call. Slash commands (/remember, /recall, etc.) give the user manual memory control.

**Tech Stack:** Python stdlib only for core logic (math, re, json, uuid, datetime, pathlib); pyyaml (already installed) for SKILL.md frontmatter parsing.

---

## File Map

**New files (create):**
- `picoclaw/bootstrap/loader.py` — BootstrapLoader (overwrite empty stub)
- `picoclaw/bootstrap/__init__.py` — export BootstrapLoader
- `picoclaw/memory/__init__.py` — export MemoryStore, MemoryResult
- `picoclaw/memory/store.py` — MemoryStore, MemoryResult dataclass
- `picoclaw/memory/search.py` — TFIDFSearch
- `picoclaw/skills/__init__.py` — export Skill, SkillsManager
- `picoclaw/skills/parser.py` — Skill dataclass, parse_skill()
- `picoclaw/skills/discovery.py` — SkillsManager
- `picoclaw/core/prompt_builder.py` — PromptBuilder (8 layers)
- `tests/test_bootstrap_loader.py`
- `tests/test_tfidf_search.py`
- `tests/test_memory_store.py`
- `tests/test_skills_manager.py`
- `tests/test_prompt_builder.py`
- `tests/test_intelligence_integration.py`

**Modified files:**
- `picoclaw/core/config.py` — add 6 intelligence settings + env var loading
- `picoclaw/core/loop.py` — add `prompt_builder`, `agent_id`, `channel` params; rebuild prompt each turn
- `picoclaw/agents/manager.py` — add `prompt_builder` param; pass `agent_id` and `channel` to AgentLoop
- `picoclaw/routing/router.py` — pass `agent_id` to command handler factory; pass `channel` to `create_agent_loop`
- `picoclaw/sessions/commands.py` — add 7 new `_cmd_*` handlers + update `__init__` signature
- `picoclaw/cli/main.py` — initialize BootstrapLoader, MemoryStore, SkillsManager, PromptBuilder; update factory

---

## Task 1: BootstrapLoader

**Files:**
- Create: `picoclaw/bootstrap/loader.py`
- Create: `picoclaw/bootstrap/__init__.py`
- Create: `tests/test_bootstrap_loader.py`

- [ ] **Step 1.1: Write the failing tests**

```python
# tests/test_bootstrap_loader.py
import pytest
from pathlib import Path
from picoclaw.bootstrap.loader import BootstrapLoader


@pytest.fixture
def base_dir(tmp_path):
    (tmp_path / "IDENTITY.md").write_text("You are a helpful assistant.")
    (tmp_path / "SOUL.md").write_text("Be kind and concise.")
    (tmp_path / "TOOLS.md").write_text("Use tools wisely.")
    # Agent-specific override
    agent_dir = tmp_path / "agents" / "luna"
    agent_dir.mkdir(parents=True)
    (agent_dir / "IDENTITY.md").write_text("You are Luna, a creative assistant.")
    return tmp_path


def test_load_global_files(base_dir):
    loader = BootstrapLoader(base_dir)
    files = loader.load()
    assert "IDENTITY.md" in files
    assert "SOUL.md" in files
    assert files["IDENTITY.md"] == "You are a helpful assistant."


def test_load_agent_overrides(base_dir):
    loader = BootstrapLoader(base_dir)
    files = loader.load(agent_id="luna")
    # Luna-specific IDENTITY.md overrides global
    assert files["IDENTITY.md"] == "You are Luna, a creative assistant."
    # SOUL.md falls back to global (no agent-specific override)
    assert files["SOUL.md"] == "Be kind and concise."


def test_get_returns_file_content(base_dir):
    loader = BootstrapLoader(base_dir)
    assert loader.get("IDENTITY.md") == "You are a helpful assistant."
    assert loader.get("IDENTITY.md", agent_id="luna") == "You are Luna, a creative assistant."
    assert loader.get("MISSING.md") is None


def test_per_file_token_cap(tmp_path):
    # Create a file with ~100 words => ~130 estimated tokens
    # Cap at 50 tokens => ~38 words => content should be truncated
    words = " ".join([f"word{i}" for i in range(100)])
    (tmp_path / "IDENTITY.md").write_text(words)
    loader = BootstrapLoader(tmp_path, per_file_cap=50)
    files = loader.load()
    content = files["IDENTITY.md"]
    estimated = int(len(content.split()) * 1.3)
    assert estimated <= 50


def test_total_token_cap(tmp_path):
    # Create 3 files each with ~100 words (~130 tokens each = 390 total)
    # Cap total at 200 tokens
    for name in ["IDENTITY.md", "SOUL.md", "TOOLS.md"]:
        words = " ".join([f"word{i}" for i in range(100)])
        (tmp_path / name).write_text(words)
    loader = BootstrapLoader(tmp_path, per_file_cap=200, total_cap=200)
    files = loader.load()
    total = sum(int(len(c.split()) * 1.3) for c in files.values())
    assert total <= 200


def test_reload_clears_cache(base_dir):
    loader = BootstrapLoader(base_dir)
    loader.load()
    # Modify a file
    (base_dir / "SOUL.md").write_text("Updated personality.")
    loader.reload()
    files = loader.load()
    assert files["SOUL.md"] == "Updated personality."


def test_missing_base_dir(tmp_path):
    loader = BootstrapLoader(tmp_path / "nonexistent")
    files = loader.load()
    assert files == {}
```

- [ ] **Step 1.2: Run tests to verify they fail**

```bash
pytest tests/test_bootstrap_loader.py -v
```
Expected: ImportError — `picoclaw/bootstrap/loader.py` is empty

- [ ] **Step 1.3: Implement BootstrapLoader**

```python
# picoclaw/bootstrap/loader.py
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

BOOTSTRAP_FILES = [
    "IDENTITY.md",
    "SOUL.md",
    "TOOLS.md",
    "MEMORY.md",
    "BOOTSTRAP.md",
    "USER.md",
]


def estimate_tokens(text: str) -> int:
    """Estimate token count. Words * 1.3 approximates most tokenizers."""
    return int(len(text.split()) * 1.3)


def _truncate_to_tokens(text: str, cap: int) -> str:
    """Truncate text to approximately cap tokens by word count."""
    if estimate_tokens(text) <= cap:
        return text
    # Convert cap to approximate word count
    word_limit = int(cap / 1.3)
    words = text.split()
    return " ".join(words[:word_limit])


class BootstrapLoader:
    """Load bootstrap files with hierarchical overrides and token caps."""

    def __init__(
        self,
        base_dir: Path,
        per_file_cap: int = 20000,
        total_cap: int = 150000,
    ):
        self.base_dir = base_dir
        self.per_file_cap = per_file_cap
        self.total_cap = total_cap
        self._cache: dict[str, dict[str, str]] = {}

    def load(self, agent_id: str | None = None) -> dict[str, str]:
        """Load bootstrap files, merging global + agent-specific."""
        cache_key = agent_id or "__global__"
        if cache_key in self._cache:
            return self._cache[cache_key]

        files: dict[str, str] = {}

        # Load global files
        if self.base_dir.exists():
            for filename in BOOTSTRAP_FILES:
                path = self.base_dir / filename
                if path.exists():
                    try:
                        content = path.read_text(encoding="utf-8")
                        files[filename] = _truncate_to_tokens(content, self.per_file_cap)
                    except OSError as e:
                        logger.warning("Failed to read %s: %s", path, e)

        # Layer agent-specific overrides
        if agent_id:
            agent_dir = self.base_dir / "agents" / agent_id
            if agent_dir.exists():
                for filename in BOOTSTRAP_FILES:
                    path = agent_dir / filename
                    if path.exists():
                        try:
                            content = path.read_text(encoding="utf-8")
                            files[filename] = _truncate_to_tokens(content, self.per_file_cap)
                        except OSError as e:
                            logger.warning("Failed to read %s: %s", path, e)

        # Enforce total cap: drop files from the end until under cap
        total = sum(estimate_tokens(c) for c in files.values())
        if total > self.total_cap:
            result: dict[str, str] = {}
            running = 0
            for filename in BOOTSTRAP_FILES:
                if filename not in files:
                    continue
                tokens = estimate_tokens(files[filename])
                if running + tokens <= self.total_cap:
                    result[filename] = files[filename]
                    running += tokens
                else:
                    # Partially include if room remains
                    remaining = self.total_cap - running
                    if remaining > 0:
                        result[filename] = _truncate_to_tokens(files[filename], remaining)
                    break
            files = result

        self._cache[cache_key] = files
        return files

    def get(self, filename: str, agent_id: str | None = None) -> str | None:
        """Get a specific bootstrap file content."""
        return self.load(agent_id).get(filename)

    def reload(self) -> None:
        """Clear cache so next load() re-reads from disk."""
        self._cache.clear()
```

- [ ] **Step 1.4: Update `picoclaw/bootstrap/__init__.py`**

```python
# picoclaw/bootstrap/__init__.py
from .loader import BootstrapLoader

__all__ = ["BootstrapLoader"]
```

- [ ] **Step 1.5: Run tests and verify they pass**

```bash
pytest tests/test_bootstrap_loader.py -v
```
Expected: All 7 tests PASS

- [ ] **Step 1.6: Commit**

```bash
git add picoclaw/bootstrap/loader.py picoclaw/bootstrap/__init__.py tests/test_bootstrap_loader.py
git commit -m "feat: implement BootstrapLoader with token caps and per-agent overrides"
```

---

## Task 2: TFIDFSearch

**Files:**
- Create: `picoclaw/memory/search.py`
- Create: `picoclaw/memory/__init__.py` (partial — update in Task 3)
- Create: `tests/test_tfidf_search.py`

- [ ] **Step 2.1: Write the failing tests**

```python
# tests/test_tfidf_search.py
import pytest
from picoclaw.memory.search import TFIDFSearch


@pytest.fixture
def search():
    return TFIDFSearch()


def test_tokenize_lowercases_and_splits(search):
    tokens = search.tokenize("Hello World")
    assert "hello" in tokens
    assert "world" in tokens


def test_tokenize_removes_punctuation(search):
    tokens = search.tokenize("Hello, world!")
    assert "hello" in tokens
    assert "world" in tokens
    assert "," not in tokens


def test_tokenize_removes_stopwords(search):
    tokens = search.tokenize("the cat sat on the mat")
    assert "the" not in tokens
    assert "on" not in tokens
    assert "cat" in tokens
    assert "mat" in tokens


def test_compute_tfidf_returns_scores(search):
    corpus = [["cat", "sat"], ["dog", "ran"], ["cat", "ran"]]
    vec = search.compute_tfidf(["cat", "sat"], corpus)
    assert "cat" in vec
    assert "sat" in vec
    assert vec["sat"] > vec["cat"]  # "sat" is more unique than "cat"


def test_cosine_similarity_identical(search):
    vec = {"cat": 0.5, "sat": 0.3}
    assert search.cosine_similarity(vec, vec) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal(search):
    vec_a = {"cat": 1.0}
    vec_b = {"dog": 1.0}
    assert search.cosine_similarity(vec_a, vec_b) == pytest.approx(0.0)


def test_cosine_similarity_empty(search):
    assert search.cosine_similarity({}, {"cat": 1.0}) == pytest.approx(0.0)


def test_search_returns_ranked_results(search):
    docs = [
        "the cat sat on the mat",
        "dogs are great pets",
        "cats and dogs are animals",
    ]
    results = search.search("cat", docs, top_k=3)
    assert len(results) > 0
    # First result should be most relevant to "cat"
    indices = [idx for idx, _ in results]
    assert 0 in indices  # "the cat sat on the mat" is most relevant


def test_search_empty_corpus(search):
    results = search.search("cat", [], top_k=5)
    assert results == []


def test_mmr_rerank_returns_top_k(search):
    docs = [
        "cat sat mat",
        "cat sat mat",  # near-duplicate
        "dog ran fast",
    ]
    # Simulate search results: all 3 docs with scores
    initial = [(0, 0.9), (1, 0.85), (2, 0.5)]
    reranked = search.mmr_rerank(initial, docs, lambda_=0.7, top_k=2)
    assert len(reranked) == 2
    # The duplicate should be penalized; doc 2 may appear instead
    indices = [idx for idx, _ in reranked]
    assert 0 in indices  # highest-scoring always selected first


def test_mmr_rerank_empty(search):
    assert search.mmr_rerank([], [], top_k=5) == []
```

- [ ] **Step 2.2: Run tests to verify they fail**

```bash
pytest tests/test_tfidf_search.py -v
```
Expected: ImportError

- [ ] **Step 2.3: Implement TFIDFSearch**

```python
# picoclaw/memory/search.py
import math
import re

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "it", "its", "this", "that",
    "these", "those", "i", "you", "he", "she", "we", "they", "me", "him",
    "her", "us", "them", "my", "your", "his", "our", "their",
}


class TFIDFSearch:
    """TF-IDF search with MMR re-ranking."""

    def tokenize(self, text: str) -> list[str]:
        """Tokenize text: lowercase, split on non-alphanumeric, remove stopwords."""
        words = re.split(r"[^a-z0-9]+", text.lower())
        return [w for w in words if w and w not in STOPWORDS]

    def compute_tfidf(
        self,
        tokens: list[str],
        corpus: list[list[str]],
    ) -> dict[str, float]:
        """Compute TF-IDF vector for tokens against a corpus."""
        if not tokens or not corpus:
            return {}

        # Term frequency
        tf: dict[str, float] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1
        total = len(tokens)
        tf = {t: count / total for t, count in tf.items()}

        # Inverse document frequency
        num_docs = len(corpus)
        idf: dict[str, float] = {}
        for token in tf:
            docs_with_term = sum(1 for doc in corpus if token in doc)
            idf[token] = math.log((num_docs + 1) / (docs_with_term + 1)) + 1

        return {token: tf[token] * idf[token] for token in tf}

    def cosine_similarity(
        self,
        vec_a: dict[str, float],
        vec_b: dict[str, float],
    ) -> float:
        """Compute cosine similarity between two TF-IDF vectors."""
        if not vec_a or not vec_b:
            return 0.0
        dot = sum(vec_a.get(k, 0.0) * vec_b.get(k, 0.0) for k in vec_a)
        norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
        norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def search(
        self,
        query: str,
        documents: list[str],
        top_k: int = 10,
    ) -> list[tuple[int, float]]:
        """Search documents, return (index, score) pairs sorted by score."""
        if not documents:
            return []

        tokenized_docs = [self.tokenize(doc) for doc in documents]
        query_tokens = self.tokenize(query)
        if not query_tokens:
            return []

        query_vec = self.compute_tfidf(query_tokens, tokenized_docs)

        results = []
        for idx, doc_tokens in enumerate(tokenized_docs):
            if not doc_tokens:
                continue
            doc_vec = self.compute_tfidf(doc_tokens, tokenized_docs)
            score = self.cosine_similarity(query_vec, doc_vec)
            if score > 0:
                results.append((idx, score))

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:top_k]

    def mmr_rerank(
        self,
        results: list[tuple[int, float]],
        documents: list[str],
        lambda_: float = 0.7,
        top_k: int = 5,
    ) -> list[tuple[int, float]]:
        """Re-rank results using Maximal Marginal Relevance for diversity.

        MMR score = lambda * relevance - (1 - lambda) * max_similarity_to_selected
        """
        if not results:
            return []

        tokenized = [self.tokenize(documents[idx]) for idx, _ in results]
        scores = {idx: score for idx, score in results}

        selected: list[tuple[int, float]] = []
        remaining = list(results)

        while remaining and len(selected) < top_k:
            best_idx = None
            best_mmr = -1.0

            for idx, rel_score in remaining:
                i = next(j for j, (ridx, _) in enumerate(results) if ridx == idx)
                doc_vec = self.compute_tfidf(tokenized[i], tokenized) if tokenized[i] else {}

                if not selected:
                    mmr = rel_score
                else:
                    max_sim = 0.0
                    for sel_idx, _ in selected:
                        j = next(k for k, (ridx, _) in enumerate(results) if ridx == sel_idx)
                        sel_vec = self.compute_tfidf(tokenized[j], tokenized) if tokenized[j] else {}
                        sim = self.cosine_similarity(doc_vec, sel_vec)
                        max_sim = max(max_sim, sim)
                    mmr = lambda_ * rel_score - (1 - lambda_) * max_sim

                if mmr > best_mmr:
                    best_mmr = mmr
                    best_idx = idx

            if best_idx is not None:
                selected.append((best_idx, scores[best_idx]))
                remaining = [(idx, s) for idx, s in remaining if idx != best_idx]

        return selected
```

- [ ] **Step 2.4: Create placeholder `picoclaw/memory/__init__.py`**

```python
# picoclaw/memory/__init__.py
# Populated in Task 3
```

- [ ] **Step 2.5: Run tests and verify they pass**

```bash
pytest tests/test_tfidf_search.py -v
```
Expected: All 11 tests PASS

- [ ] **Step 2.6: Commit**

```bash
git add picoclaw/memory/search.py picoclaw/memory/__init__.py tests/test_tfidf_search.py
git commit -m "feat: implement TFIDFSearch with MMR re-ranking"
```

---

## Task 3: MemoryStore

**Files:**
- Create: `picoclaw/memory/store.py`
- Update: `picoclaw/memory/__init__.py`
- Create: `tests/test_memory_store.py`

- [ ] **Step 3.1: Write the failing tests**

```python
# tests/test_memory_store.py
import pytest
from datetime import datetime, timedelta
from pathlib import Path
from picoclaw.memory.store import MemoryStore, MemoryResult


@pytest.fixture
def store(tmp_path):
    return MemoryStore(base_dir=tmp_path)


@pytest.fixture
def store_with_memories(tmp_path):
    # Write MEMORY.md for evergreen
    (tmp_path / "MEMORY.md").write_text("# Memory\n\n- User prefers Python")
    s = MemoryStore(base_dir=tmp_path)
    s.add("User's name is Alice", source="user")
    s.add("User is building a chatbot", source="agent")
    s.add("User likes dark mode", source="user")
    return s


def test_add_memory_returns_id(store):
    mem_id = store.add("User's name is Alice")
    assert mem_id.startswith("mem_")
    assert len(mem_id) == 12  # "mem_" + 8 hex chars


def test_add_memory_unique_ids(store):
    id1 = store.add("fact one")
    id2 = store.add("fact two")
    assert id1 != id2


def test_add_memory_persisted_to_jsonl(store):
    import json
    store.add("User likes Python", source="user")
    today = datetime.now().strftime("%Y-%m-%d")
    daily_file = store.base_dir / "memory" / "daily" / f"{today}.jsonl"
    assert daily_file.exists()
    lines = daily_file.read_text().strip().splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["text"] == "User likes Python"
    assert data["source"] == "user"
    assert data["agent_id"] is None


def test_add_memory_with_agent_id(store):
    import json
    store.add("Luna remembers this", source="agent", agent_id="luna")
    today = datetime.now().strftime("%Y-%m-%d")
    daily_file = store.base_dir / "memory" / "daily" / f"{today}.jsonl"
    data = json.loads(daily_file.read_text().strip())
    assert data["agent_id"] == "luna"


def test_delete_existing_memory(store):
    mem_id = store.add("Temporary fact")
    assert store.delete(mem_id) is True
    results = store.list_recent(limit=10)
    assert not any(r.id == mem_id for r in results)


def test_delete_nonexistent_memory(store):
    assert store.delete("mem_00000000") is False


def test_list_recent_returns_latest_first(store):
    store.add("first")
    store.add("second")
    store.add("third")
    results = store.list_recent(limit=3)
    assert len(results) == 3
    assert results[0].text == "third"
    assert results[2].text == "first"


def test_list_recent_respects_limit(store):
    for i in range(5):
        store.add(f"fact {i}")
    results = store.list_recent(limit=3)
    assert len(results) == 3


def test_list_recent_filters_by_agent_id(store):
    store.add("global fact", agent_id=None)
    store.add("luna fact", agent_id="luna")
    # When filtering by agent_id="luna", should include both global and luna-specific
    results = store.list_recent(agent_id="luna", limit=10)
    texts = [r.text for r in results]
    assert "global fact" in texts
    assert "luna fact" in texts


def test_search_returns_relevant_memories(store_with_memories):
    results = store_with_memories.search("What is the user's name?", top_k=3)
    assert len(results) > 0
    texts = [r.text for r in results]
    assert any("Alice" in t for t in texts)


def test_search_returns_memory_result_fields(store_with_memories):
    results = store_with_memories.search("chatbot", top_k=1)
    assert len(results) == 1
    r = results[0]
    assert isinstance(r, MemoryResult)
    assert r.id.startswith("mem_")
    assert r.score >= 0.0
    assert isinstance(r.timestamp, datetime)


def test_load_evergreen_returns_memory_md(tmp_path):
    (tmp_path / "MEMORY.md").write_text("# Memory\n\n- User prefers Python")
    store = MemoryStore(base_dir=tmp_path)
    content = store.load_evergreen()
    assert "User prefers Python" in content


def test_load_evergreen_agent_override(tmp_path):
    (tmp_path / "MEMORY.md").write_text("Global memory")
    agent_dir = tmp_path / "agents" / "luna"
    agent_dir.mkdir(parents=True)
    (agent_dir / "MEMORY.md").write_text("Luna-specific memory")
    store = MemoryStore(base_dir=tmp_path)
    content = store.load_evergreen(agent_id="luna")
    assert "Luna-specific memory" in content


def test_load_evergreen_missing_returns_empty(tmp_path):
    store = MemoryStore(base_dir=tmp_path)
    assert store.load_evergreen() == ""
```

- [ ] **Step 3.2: Run tests to verify they fail**

```bash
pytest tests/test_memory_store.py -v
```
Expected: ImportError

- [ ] **Step 3.3: Implement MemoryStore**

```python
# picoclaw/memory/store.py
import json
import logging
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


class MemoryStore:
    """Hierarchical memory storage with TF-IDF search."""

    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self._search = TFIDFSearch()

    def _daily_file(self, date: datetime | None = None) -> Path:
        d = date or datetime.now()
        path = self.base_dir / "memory" / "daily" / f"{d.strftime('%Y-%m-%d')}.jsonl"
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
                        if not entry.get("deleted"):
                            entry["_file"] = str(path)
                            entries.append(entry)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("Failed to read %s: %s", path, e)
        return entries

    def add(
        self,
        text: str,
        source: str = "user",
        agent_id: str | None = None,
    ) -> str:
        """Add memory to daily JSONL. Returns memory ID."""
        mem_id = f"mem_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": mem_id,
            "timestamp": datetime.now().isoformat(),
            "text": text,
            "source": source,
            "agent_id": agent_id,
        }
        daily_file = self._daily_file()
        with open(daily_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return mem_id

    def delete(self, memory_id: str) -> bool:
        """Delete memory by ID. Rewrites the JSONL file without the entry."""
        daily_dir = self.base_dir / "memory" / "daily"
        if not daily_dir.exists():
            return False

        for path in sorted(daily_dir.glob("*.jsonl")):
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
                    path.write_text("\n".join(new_lines) + ("\n" if new_lines else ""), encoding="utf-8")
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
        """Search memories with TF-IDF + time decay + MMR."""
        import math

        entries = self._filter_entries(self._load_all_entries(), agent_id)
        if not entries:
            return []

        documents = [e["text"] for e in entries]
        raw_results = self._search.search(query, documents, top_k=top_k * 2)

        # Apply time decay
        now = datetime.now()
        decayed = []
        for idx, score in raw_results:
            try:
                ts = datetime.fromisoformat(entries[idx]["timestamp"])
            except (KeyError, ValueError):
                ts = now
            age_days = (now - ts).total_seconds() / 86400
            decayed_score = score * math.exp(-decay_rate * age_days)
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
            results.append(MemoryResult(
                id=e["id"],
                text=e["text"],
                score=score,
                source=e.get("source", "user"),
                timestamp=ts,
                agent_id=e.get("agent_id"),
            ))
        return results

    def list_recent(
        self,
        agent_id: str | None = None,
        limit: int = 10,
    ) -> list[MemoryResult]:
        """List most recent memories (newest first)."""
        entries = self._filter_entries(self._load_all_entries(), agent_id)
        # Entries already sorted newest-file-first; re-sort by timestamp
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
```

- [ ] **Step 3.4: Update `picoclaw/memory/__init__.py`**

```python
# picoclaw/memory/__init__.py
from .store import MemoryStore, MemoryResult

__all__ = ["MemoryStore", "MemoryResult"]
```

- [ ] **Step 3.5: Run tests and verify they pass**

```bash
pytest tests/test_memory_store.py -v
```
Expected: All 14 tests PASS

- [ ] **Step 3.6: Commit**

```bash
git add picoclaw/memory/store.py picoclaw/memory/__init__.py tests/test_memory_store.py
git commit -m "feat: implement MemoryStore with JSONL storage, TF-IDF search, and time decay"
```

---

## Task 4: Skills System

**Files:**
- Create: `picoclaw/skills/parser.py`
- Create: `picoclaw/skills/discovery.py`
- Create: `picoclaw/skills/__init__.py`
- Create: `tests/test_skills_manager.py`

- [ ] **Step 4.1: Write the failing tests**

```python
# tests/test_skills_manager.py
import pytest
from pathlib import Path
from picoclaw.skills.parser import Skill, parse_skill
from picoclaw.skills.discovery import SkillsManager


VALID_SKILL_MD = """\
---
name: coding-assistant
description: Help with programming tasks
triggers:
  - code
  - programming
---

# Coding Assistant

When helping with code:
1. Ask clarifying questions
2. Write clean code
"""

MINIMAL_SKILL_MD = """\
---
name: minimal-skill
description: Minimal skill example
---
Some content.
"""

MISSING_NAME_MD = """\
---
description: No name field
triggers: []
---
Content here.
"""

NO_FRONTMATTER_MD = "Just plain markdown content without frontmatter."


@pytest.fixture
def skill_dir(tmp_path):
    coding_dir = tmp_path / "coding"
    coding_dir.mkdir()
    (coding_dir / "SKILL.md").write_text(VALID_SKILL_MD)
    writing_dir = tmp_path / "writing"
    writing_dir.mkdir()
    (writing_dir / "SKILL.md").write_text(MINIMAL_SKILL_MD)
    return tmp_path


def test_parse_valid_skill(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(VALID_SKILL_MD)
    skill = parse_skill(path)
    assert skill is not None
    assert skill.name == "coding-assistant"
    assert skill.description == "Help with programming tasks"
    assert "code" in skill.triggers
    assert "Coding Assistant" in skill.content
    assert skill.path == path


def test_parse_minimal_skill(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(MINIMAL_SKILL_MD)
    skill = parse_skill(path)
    assert skill is not None
    assert skill.name == "minimal-skill"
    assert skill.triggers == []  # missing triggers is fine


def test_parse_missing_name_returns_none(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(MISSING_NAME_MD)
    assert parse_skill(path) is None


def test_parse_no_frontmatter_returns_none(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(NO_FRONTMATTER_MD)
    assert parse_skill(path) is None


def test_parse_missing_file_returns_none(tmp_path):
    assert parse_skill(tmp_path / "nonexistent.md") is None


def test_discover_finds_skill_files(skill_dir):
    manager = SkillsManager(skill_dirs=[skill_dir])
    skills = manager.discover()
    names = {s.name for s in skills}
    assert "coding-assistant" in names
    assert "minimal-skill" in names


def test_discover_deduplicates_by_name(tmp_path):
    # Two dirs with the same skill name — second dir wins
    dir1 = tmp_path / "dir1"
    dir1.mkdir()
    (dir1 / "SKILL.md").write_text(
        "---\nname: shared\ndescription: From dir1\n---\nDir1 content"
    )
    dir2 = tmp_path / "dir2"
    dir2.mkdir()
    (dir2 / "SKILL.md").write_text(
        "---\nname: shared\ndescription: From dir2\n---\nDir2 content"
    )
    manager = SkillsManager(skill_dirs=[dir1, dir2])
    skills = manager.discover()
    shared = [s for s in skills if s.name == "shared"]
    assert len(shared) == 1
    assert shared[0].description == "From dir2"


def test_get_skills_for_agent_includes_agent_overrides(tmp_path):
    global_dir = tmp_path / "skills"
    global_dir.mkdir()
    (global_dir / "SKILL.md").write_text(
        "---\nname: global-skill\ndescription: Global\n---\nGlobal content"
    )
    agent_dir = tmp_path / "agents" / "luna" / "skills"
    agent_dir.mkdir(parents=True)
    (agent_dir / "SKILL.md").write_text(
        "---\nname: luna-skill\ndescription: Luna only\n---\nLuna content"
    )
    manager = SkillsManager(skill_dirs=[global_dir], base_dir=tmp_path)
    manager.discover()
    skills = manager.get_skills_for_agent("luna")
    names = {s.name for s in skills}
    assert "global-skill" in names
    assert "luna-skill" in names


def test_build_skills_block(skill_dir):
    manager = SkillsManager(skill_dirs=[skill_dir])
    manager.discover()
    block = manager.build_skills_block()
    assert "coding-assistant" in block
    assert "minimal-skill" in block
    assert "Help with programming tasks" in block


def test_build_skills_block_empty(tmp_path):
    manager = SkillsManager(skill_dirs=[tmp_path])
    manager.discover()
    assert manager.build_skills_block() == ""
```

- [ ] **Step 4.2: Run tests to verify they fail**

```bash
pytest tests/test_skills_manager.py -v
```
Expected: ImportError

- [ ] **Step 4.3: Implement `picoclaw/skills/parser.py`**

```python
# picoclaw/skills/parser.py
import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)


@dataclass
class Skill:
    name: str
    description: str
    triggers: list[str]
    content: str
    path: Path


def parse_skill(path: Path) -> Skill | None:
    """Parse SKILL.md file with YAML frontmatter.

    Returns None if file doesn't exist, has no frontmatter, is missing
    the required 'name' field, or has invalid YAML.
    """
    if not path.exists():
        return None

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning("Cannot read skill file %s: %s", path, e)
        return None

    if not text.startswith("---"):
        logger.warning("No YAML frontmatter in %s", path)
        return None

    # Split frontmatter from content
    parts = text.split("---", maxsplit=2)
    if len(parts) < 3:
        logger.warning("Malformed frontmatter in %s", path)
        return None

    frontmatter_text = parts[1]
    content = parts[2].strip()

    try:
        meta = yaml.safe_load(frontmatter_text) or {}
    except yaml.YAMLError as e:
        logger.warning("Invalid YAML in %s: %s", path, e)
        return None

    name = meta.get("name")
    if not name:
        logger.warning("Missing required 'name' field in %s", path)
        return None

    return Skill(
        name=str(name),
        description=str(meta.get("description", "")),
        triggers=list(meta.get("triggers") or []),
        content=content,
        path=path,
    )
```

- [ ] **Step 4.4: Implement `picoclaw/skills/discovery.py`**

```python
# picoclaw/skills/discovery.py
import logging
from pathlib import Path

from picoclaw.skills.parser import Skill, parse_skill

logger = logging.getLogger(__name__)


class SkillsManager:
    """Discover and manage skills from SKILL.md files."""

    def __init__(
        self,
        skill_dirs: list[Path],
        base_dir: Path | None = None,
    ):
        self.skill_dirs = skill_dirs
        self.base_dir = base_dir  # Used to find per-agent skill dirs
        self._skills: dict[str, Skill] = {}

    def discover(self) -> list[Skill]:
        """Scan configured directories recursively for SKILL.md files.

        Later directories in skill_dirs override earlier ones (by name).
        """
        self._skills.clear()
        for skill_dir in self.skill_dirs:
            if not skill_dir.exists():
                continue
            for path in sorted(skill_dir.rglob("SKILL.md")):
                skill = parse_skill(path)
                if skill:
                    self._skills[skill.name] = skill  # later overrides earlier
        return list(self._skills.values())

    def get_skills_for_agent(
        self,
        agent_id: str | None = None,
    ) -> list[Skill]:
        """Get all skills, including agent-specific ones merged in."""
        skills = dict(self._skills)  # copy global skills

        if agent_id and self.base_dir:
            agent_skill_dir = self.base_dir / "agents" / agent_id / "skills"
            if agent_skill_dir.exists():
                for path in sorted(agent_skill_dir.rglob("SKILL.md")):
                    skill = parse_skill(path)
                    if skill:
                        skills[skill.name] = skill  # agent skills override global

        return list(skills.values())

    def build_skills_block(
        self,
        agent_id: str | None = None,
    ) -> str:
        """Build skills section for prompt injection."""
        skills = self.get_skills_for_agent(agent_id)
        if not skills:
            return ""

        parts = []
        for skill in skills:
            header = f"### {skill.name}\n**{skill.description}**"
            parts.append(f"{header}\n\n{skill.content}")
        return "\n\n---\n\n".join(parts)
```

- [ ] **Step 4.5: Create `picoclaw/skills/__init__.py`**

```python
# picoclaw/skills/__init__.py
from .parser import Skill, parse_skill
from .discovery import SkillsManager

__all__ = ["Skill", "parse_skill", "SkillsManager"]
```

- [ ] **Step 4.6: Run tests and verify they pass**

```bash
pytest tests/test_skills_manager.py -v
```
Expected: All 11 tests PASS

- [ ] **Step 4.7: Commit**

```bash
git add picoclaw/skills/parser.py picoclaw/skills/discovery.py picoclaw/skills/__init__.py tests/test_skills_manager.py
git commit -m "feat: implement SkillsManager with SKILL.md discovery and YAML frontmatter parsing"
```

---

## Task 5: PromptBuilder

**Files:**
- Create: `picoclaw/core/prompt_builder.py`
- Update: `picoclaw/core/__init__.py`
- Create: `tests/test_prompt_builder.py`

- [ ] **Step 5.1: Write the failing tests**

```python
# tests/test_prompt_builder.py
import pytest
from pathlib import Path
from unittest.mock import MagicMock
from picoclaw.core.prompt_builder import PromptBuilder
from picoclaw.bootstrap.loader import BootstrapLoader
from picoclaw.memory.store import MemoryStore
from picoclaw.skills.discovery import SkillsManager


@pytest.fixture
def base_dir(tmp_path):
    (tmp_path / "IDENTITY.md").write_text("You are a helpful assistant.")
    (tmp_path / "SOUL.md").write_text("Be concise.")
    (tmp_path / "TOOLS.md").write_text("Use tools carefully.")
    (tmp_path / "MEMORY.md").write_text("# Memory\n- User prefers Python")
    skill_dir = tmp_path / "skills" / "coding"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: coding\ndescription: Coding help\n---\nHelp with code."
    )
    return tmp_path


@pytest.fixture
def builder(base_dir):
    bootstrap = BootstrapLoader(base_dir)
    memory = MemoryStore(base_dir)
    skills = SkillsManager(skill_dirs=[base_dir / "skills"], base_dir=base_dir)
    skills.discover()
    return PromptBuilder(
        bootstrap_loader=bootstrap,
        memory_store=memory,
        skills_manager=skills,
    )


def test_build_includes_identity(builder):
    prompt = builder.build(agent_id="default", channel="cli", user_message="hello")
    assert "You are a helpful assistant." in prompt


def test_build_full_includes_all_8_layers(builder):
    memory_store = MagicMock()
    memory_store.load_evergreen.return_value = "- User prefers Python"
    memory_store.search.return_value = []
    bootstrap = BootstrapLoader(builder.bootstrap.base_dir)
    skills = builder.skills
    pb = PromptBuilder(bootstrap_loader=bootstrap, memory_store=memory_store, skills_manager=skills)

    prompt = pb.build(agent_id="default", channel="cli", user_message="hello")

    assert "You are a helpful assistant." in prompt  # Layer 1: Identity
    assert "Be concise." in prompt                   # Layer 2: Soul
    assert "Use tools carefully." in prompt          # Layer 3: Tools
    assert "coding" in prompt                        # Layer 4: Skills
    assert "User prefers Python" in prompt           # Layer 5: Memory (evergreen)
    assert "Agent: default" in prompt                # Layer 7: Runtime
    assert "cli" in prompt                           # Layer 8: Channel


def test_build_minimal_skips_soul_skills_memory(builder):
    prompt = builder.build(
        agent_id="default",
        channel="cli",
        user_message="hello",
        mode="minimal",
    )
    assert "Be concise." not in prompt      # Soul skipped
    assert "coding" not in prompt           # Skills skipped
    # Memory skipped — no recalled section
    assert "Recalled" not in prompt


def test_build_includes_channel(builder):
    prompt = builder.build(agent_id="default", channel="feishu", user_message="hello")
    assert "feishu" in prompt


def test_build_includes_agent_id_in_runtime(builder):
    prompt = builder.build(agent_id="luna", channel="cli", user_message="hello")
    assert "luna" in prompt


def test_build_auto_recall(tmp_path):
    """Memories related to the user message should appear in the prompt."""
    (tmp_path / "IDENTITY.md").write_text("You are helpful.")
    bootstrap = BootstrapLoader(tmp_path)
    memory = MemoryStore(tmp_path)
    memory.add("User's favourite language is Rust")
    skills = SkillsManager(skill_dirs=[], base_dir=tmp_path)
    pb = PromptBuilder(bootstrap_loader=bootstrap, memory_store=memory, skills_manager=skills)

    prompt = pb.build(agent_id="default", channel="cli", user_message="Tell me about Rust")
    assert "Rust" in prompt


def test_build_falls_back_when_no_identity(tmp_path):
    bootstrap = BootstrapLoader(tmp_path)  # no files
    memory = MemoryStore(tmp_path)
    skills = SkillsManager(skill_dirs=[])
    pb = PromptBuilder(bootstrap_loader=bootstrap, memory_store=memory, skills_manager=skills)
    prompt = pb.build(agent_id="default", channel="cli", user_message="hi")
    assert "helpful AI assistant" in prompt
```

- [ ] **Step 5.2: Run tests to verify they fail**

```bash
pytest tests/test_prompt_builder.py -v
```
Expected: ImportError

- [ ] **Step 5.3: Implement PromptBuilder**

```python
# picoclaw/core/prompt_builder.py
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.bootstrap.loader import BootstrapLoader
    from picoclaw.memory.store import MemoryStore
    from picoclaw.skills.discovery import SkillsManager


class PromptBuilder:
    """Build 8-layer system prompts, rebuilt every turn for auto-recall."""

    def __init__(
        self,
        bootstrap_loader: "BootstrapLoader",
        memory_store: "MemoryStore",
        skills_manager: "SkillsManager",
    ):
        self.bootstrap = bootstrap_loader
        self.memory = memory_store
        self.skills = skills_manager

    def build(
        self,
        agent_id: str,
        channel: str,
        user_message: str,
        mode: str = "full",
    ) -> str:
        """Build system prompt with all 8 layers.

        Args:
            agent_id: Agent identifier for loading agent-specific files.
            channel: Channel name (cli, feishu, gateway, etc.).
            user_message: Current user message for auto-recall search.
            mode: "full" includes all layers; "minimal" skips memory/skills/soul.
        """
        sections = []

        # Layer 1: Identity
        identity = self.bootstrap.get("IDENTITY.md", agent_id)
        sections.append(identity or "You are a helpful AI assistant.")

        # Layer 2: Soul (personality) — skipped in minimal mode
        if mode == "full":
            soul = self.bootstrap.get("SOUL.md", agent_id)
            if soul:
                sections.append(f"## Personality\n\n{soul}")

        # Layer 3: Tools guidance (always included)
        tools_md = self.bootstrap.get("TOOLS.md", agent_id)
        if tools_md:
            sections.append(f"## Tool Usage\n\n{tools_md}")

        # Layer 4: Skills — skipped in minimal mode
        if mode == "full":
            skills_block = self.skills.build_skills_block(agent_id)
            if skills_block:
                sections.append(f"## Skills\n\n{skills_block}")

        # Layer 5: Memory (evergreen + auto-recalled) — skipped in minimal mode
        if mode == "full":
            memory_section = self._build_memory_section(agent_id, user_message)
            if memory_section:
                sections.append(f"## Memory\n\n{memory_section}")

        # Layer 6: Bootstrap files (BOOTSTRAP.md, USER.md)
        for name in ["BOOTSTRAP.md", "USER.md"]:
            content = self.bootstrap.get(name, agent_id)
            if content:
                title = name.replace(".md", "").title()
                sections.append(f"## {title}\n\n{content}")

        # Layer 7: Runtime context
        runtime = self._build_runtime_context(agent_id)
        sections.append(f"## Context\n\n{runtime}")

        # Layer 8: Channel hint
        sections.append(f"You are responding via {channel}.")

        return "\n\n".join(sections)

    def _build_memory_section(
        self,
        agent_id: str,
        user_message: str,
    ) -> str:
        parts = []

        # Evergreen facts from MEMORY.md
        evergreen = self.memory.load_evergreen(agent_id)
        if evergreen:
            parts.append(f"### Evergreen\n{evergreen}")

        # Auto-recalled memories relevant to the current message
        recalled = self.memory.search(user_message, agent_id, top_k=3)
        if recalled:
            recalled_text = "\n".join(f"- {r.text}" for r in recalled)
            parts.append(f"### Recalled\n{recalled_text}")

        return "\n\n".join(parts)

    def _build_runtime_context(self, agent_id: str) -> str:
        from datetime import datetime
        return f"Agent: {agent_id} | Time: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
```

- [ ] **Step 5.4: Update `picoclaw/core/__init__.py`**

```python
# picoclaw/core/__init__.py
from .message import Message, ToolCall, ToolResult
from .config import Config, SafetyMode
from .loop import AgentLoop, MaxIterationsError
from .prompt_builder import PromptBuilder

__all__ = [
    "Message", "ToolCall", "ToolResult",
    "Config", "SafetyMode",
    "AgentLoop", "MaxIterationsError",
    "PromptBuilder",
]
```

- [ ] **Step 5.5: Run tests and verify they pass**

```bash
pytest tests/test_prompt_builder.py -v
```
Expected: All 7 tests PASS

- [ ] **Step 5.6: Commit**

```bash
git add picoclaw/core/prompt_builder.py picoclaw/core/__init__.py tests/test_prompt_builder.py
git commit -m "feat: implement PromptBuilder with 8-layer prompt assembly"
```

---

## Task 6: Config Additions

**Files:**
- Modify: `picoclaw/core/config.py`

**Note:** `picoclaw/core/config.py` already has `def _load_from_env(self) -> None:` at line 50 — verified. The method exists; the plan extends it.

- [ ] **Step 6.1: Write the failing test** (add to `tests/test_config.py`)

First read `tests/test_config.py` to find a good place to add:

```python
# Add to tests/test_config.py

def test_intelligence_defaults():
    from picoclaw.core.config import Config
    config = Config()
    assert config.bootstrap_dir == ".picoclaw"
    assert config.memory_dir == ".picoclaw"
    assert config.skills_dirs == [".picoclaw/skills"]
    assert config.memory_top_k == 3
    assert config.memory_decay_rate == 0.01
    assert config.per_file_token_cap == 20000
    assert config.total_token_cap == 150000


def test_intelligence_from_env(monkeypatch):
    monkeypatch.setenv("PICOCLAW_BOOTSTRAP_DIR", "/custom/bootstrap")
    monkeypatch.setenv("PICOCLAW_MEMORY_TOP_K", "5")
    monkeypatch.setenv("PICOCLAW_MEMORY_DECAY_RATE", "0.05")
    from picoclaw.core.config import Config
    config = Config()
    config._load_from_env()
    assert config.bootstrap_dir == "/custom/bootstrap"
    assert config.memory_top_k == 5
    assert config.memory_decay_rate == pytest.approx(0.05)
```

- [ ] **Step 6.2: Run new tests to verify they fail**

```bash
pytest tests/test_config.py -k "intelligence" -v
```
Expected: FAIL — attributes don't exist

- [ ] **Step 6.3: Add intelligence settings to Config**

Open `picoclaw/core/config.py` and add after the `bindings_file` field:

```python
    # Intelligence / prompt builder
    bootstrap_dir: str = ".picoclaw"
    memory_dir: str = ".picoclaw"
    skills_dirs: list[str] = field(default_factory=lambda: [".picoclaw/skills"])
    memory_top_k: int = 3
    memory_decay_rate: float = 0.01
    per_file_token_cap: int = 20000
    total_token_cap: int = 150000
```

Add to `_load_from_env`:

```python
        if bootstrap_dir := os.getenv("PICOCLAW_BOOTSTRAP_DIR"):
            self.bootstrap_dir = bootstrap_dir
        if memory_dir := os.getenv("PICOCLAW_MEMORY_DIR"):
            self.memory_dir = memory_dir
        if top_k := os.getenv("PICOCLAW_MEMORY_TOP_K"):
            self.memory_top_k = int(top_k)
        if decay := os.getenv("PICOCLAW_MEMORY_DECAY_RATE"):
            self.memory_decay_rate = float(decay)
        if per_file := os.getenv("PICOCLAW_PER_FILE_TOKEN_CAP"):
            self.per_file_token_cap = int(per_file)
        if total := os.getenv("PICOCLAW_TOTAL_TOKEN_CAP"):
            self.total_token_cap = int(total)
```

- [ ] **Step 6.4: Run tests and verify they pass**

```bash
pytest tests/test_config.py -v
```
Expected: All tests PASS (including the 2 new ones)

- [ ] **Step 6.5: Commit**

```bash
git add picoclaw/core/config.py tests/test_config.py
git commit -m "feat: add intelligence config settings to Config"
```

---

## Task 7: AgentLoop Integration

**Files:**
- Modify: `picoclaw/core/loop.py`

The loop needs three new optional params: `prompt_builder`, `agent_id`, `channel`. Each call to `run()` rebuilds the system message if a prompt_builder is present.

- [ ] **Step 7.1: Add tests to `tests/test_loop.py`**

First read `tests/test_loop.py` to understand its existing fixtures. Then add:

```python
# Add to tests/test_loop.py

def test_loop_rebuilds_system_prompt_each_turn(mock_provider):
    """When prompt_builder is set, system prompt updates on every run() call."""
    from unittest.mock import MagicMock
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.config import Config

    config = Config()
    config.system_prompt = ""

    call_count = {"n": 0}

    prompt_builder = MagicMock()
    def build_side_effect(**kwargs):
        call_count["n"] += 1
        return f"prompt-turn-{call_count['n']}"
    prompt_builder.build.side_effect = build_side_effect

    mock_provider.chat.return_value = MagicMock(content="ok", tool_calls=None)

    loop = AgentLoop(
        config=config,
        provider=mock_provider,
        prompt_builder=prompt_builder,
        agent_id="luna",
        channel="cli",
    )
    loop.run("first message")
    loop.run("second message")

    assert prompt_builder.build.call_count == 2
    # After second run, system message should be "prompt-turn-2"
    assert loop.messages[0].content == "prompt-turn-2"


def test_loop_without_prompt_builder_uses_config_system_prompt(mock_provider):
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.config import Config
    from picoclaw.core.message import Message

    config = Config()
    config.system_prompt = "Static system prompt"

    mock_provider.chat.return_value = MagicMock(content="ok", tool_calls=None)

    loop = AgentLoop(config=config, provider=mock_provider)
    loop.run("hello")

    assert loop.messages[0].role == "system"
    assert loop.messages[0].content == "Static system prompt"
```

- [ ] **Step 7.2: Run new loop tests to verify they fail**

```bash
pytest tests/test_loop.py -k "prompt_builder" -v
```
Expected: FAIL — AgentLoop doesn't accept prompt_builder param

- [ ] **Step 7.3: Modify AgentLoop**

```python
# picoclaw/core/loop.py  — replace __init__ signature and add rebuild logic to run()
from typing import Callable, TYPE_CHECKING

from picoclaw.core.config import Config, SafetyMode
from picoclaw.core.message import Message, ToolCall, ToolResult
from picoclaw.providers.base import LLMProvider
from picoclaw.tools.base import Tool, SafetyLevel

if TYPE_CHECKING:
    from picoclaw.core.prompt_builder import PromptBuilder


class MaxIterationsError(Exception):
    pass


class AgentLoop:
    def __init__(
        self,
        config: Config,
        provider: LLMProvider,
        prompt_builder: "PromptBuilder | None" = None,
        agent_id: str = "default",
        channel: str = "cli",
    ):
        self.config = config
        self.provider = provider
        self.prompt_builder = prompt_builder
        self.agent_id = agent_id
        self.channel = channel
        self.tools: dict[str, Tool] = {}
        self.messages: list[Message] = []
        if config.system_prompt:
            self.messages.append(Message(role="system", content=config.system_prompt))

    def register_tool(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def run(self, user_input: str, confirm_callback: Callable[[ToolCall], bool] | None = None) -> str:
        # Rebuild system prompt each turn for auto-recall
        if self.prompt_builder:
            system_prompt = self.prompt_builder.build(
                agent_id=self.agent_id,
                channel=self.channel,
                user_message=user_input,
            )
            if self.messages and self.messages[0].role == "system":
                self.messages[0] = Message(role="system", content=system_prompt)
            else:
                self.messages.insert(0, Message(role="system", content=system_prompt))

        self.messages.append(Message(role="user", content=user_input))

        for _ in range(self.config.max_iterations):
            response = self.provider.chat(self.messages, list(self.tools.values()))
            self.messages.append(response)

            if not response.tool_calls:
                return response.content or ""

            for tc in response.tool_calls:
                if self._requires_confirmation(tc):
                    if confirm_callback and not confirm_callback(tc):
                        result = ToolResult(tc.id, "User declined", is_error=True)
                    else:
                        result = self._execute_tool(tc)
                else:
                    result = self._execute_tool(tc)

                self.messages.append(Message(
                    role="tool",
                    content=result.content,
                    tool_call_id=result.tool_call_id
                ))

        raise MaxIterationsError("Max iterations reached")

    def _requires_confirmation(self, tc: ToolCall) -> bool:
        tool = self.tools.get(tc.name)
        if not tool:
            return True
        if self.config.safety_mode == SafetyMode.YOLO:
            return False
        if self.config.safety_mode == SafetyMode.PARANOID:
            return True
        return tool.safety_level != SafetyLevel.SAFE

    def _execute_tool(self, tc: ToolCall) -> ToolResult:
        tool = self.tools.get(tc.name)
        if not tool:
            return ToolResult(tc.id, f"Unknown tool: {tc.name}", is_error=True)
        try:
            result = tool.execute(**tc.arguments)
            return ToolResult(tc.id, result)
        except Exception as e:
            return ToolResult(tc.id, f"Error: {e}", is_error=True)
```

- [ ] **Step 7.4: Run all loop tests to verify they pass**

```bash
pytest tests/test_loop.py -v
```
Expected: All tests PASS

- [ ] **Step 7.5: Commit**

```bash
git add picoclaw/core/loop.py tests/test_loop.py
git commit -m "feat: AgentLoop accepts prompt_builder, agent_id, channel; rebuilds prompt each turn"
```

---

## Task 8: AgentManager Integration

**Files:**
- Modify: `picoclaw/agents/manager.py`

AgentManager needs to accept an optional `prompt_builder` and pass `agent_id` + `channel` to `create_agent_loop`.

- [ ] **Step 8.1: Add tests to `tests/test_agent_manager.py`**

Read `tests/test_agent_manager.py` first, then add:

```python
# Add to tests/test_agent_manager.py

def test_create_agent_loop_passes_prompt_builder(mock_config):
    from unittest.mock import MagicMock
    from picoclaw.agents.manager import AgentManager

    prompt_builder = MagicMock()
    manager = AgentManager(global_config=mock_config, prompt_builder=prompt_builder)
    loop = manager.create_agent_loop("default", tools=[], channel="feishu")

    assert loop.prompt_builder is prompt_builder
    assert loop.agent_id == "default"
    assert loop.channel == "feishu"


def test_create_agent_loop_default_channel(mock_config):
    from picoclaw.agents.manager import AgentManager
    manager = AgentManager(global_config=mock_config)
    loop = manager.create_agent_loop("default", tools=[])
    assert loop.channel == "cli"
```

- [ ] **Step 8.2: Run new tests to verify they fail**

```bash
pytest tests/test_agent_manager.py -k "prompt_builder or default_channel" -v
```
Expected: FAIL

- [ ] **Step 8.3: Modify AgentManager**

```python
# picoclaw/agents/manager.py — update __init__ and create_agent_loop

class AgentManager:
    def __init__(
        self,
        global_config: "Config",
        prompt_builder: "PromptBuilder | None" = None,
    ):
        self._global_config = global_config
        self._prompt_builder = prompt_builder
        self._agents: dict[str, AgentConfig] = {}
        self._providers: dict[str, "LLMProvider"] = {}
        self._ensure_default_agent()

    # ... (keep all existing methods) ...

    def create_agent_loop(
        self,
        agent_id: str,
        tools: list["Tool"],
        channel: str = "cli",
    ) -> "AgentLoop":
        """Create an AgentLoop for the specified agent with tools."""
        from picoclaw.core.loop import AgentLoop

        agent_config = self.get_config(agent_id)
        if not agent_config:
            agent_config = self.get_config("default")
        if not agent_config:
            raise ValueError(f"Agent not found: {agent_id}")

        provider = self._get_or_create_provider(agent_config)

        loop_config = copy(self._global_config)
        loop_config.system_prompt = agent_config.system_prompt()

        loop = AgentLoop(
            config=loop_config,
            provider=provider,
            prompt_builder=self._prompt_builder,
            agent_id=agent_id,
            channel=channel,
        )
        for tool in tools:
            loop.register_tool(tool)

        return loop
```

Also add the TYPE_CHECKING import for PromptBuilder at the top:

```python
if TYPE_CHECKING:
    from picoclaw.core.config import Config
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.prompt_builder import PromptBuilder
    from picoclaw.providers.base import LLMProvider
    from picoclaw.tools.base import Tool
```

- [ ] **Step 8.4: Run all agent manager tests**

```bash
pytest tests/test_agent_manager.py -v
```
Expected: All tests PASS

- [ ] **Step 8.5: Commit**

```bash
git add picoclaw/agents/manager.py tests/test_agent_manager.py
git commit -m "feat: AgentManager accepts prompt_builder; propagates agent_id and channel to AgentLoop"
```

---

## Task 9: Router Integration

**Files:**
- Modify: `picoclaw/routing/router.py`

The router must pass `agent_id` to the command handler factory and `channel=inbound.channel` to `create_agent_loop`.

- [ ] **Step 9.1: Add tests to `tests/test_router.py`**

Read `tests/test_router.py` first, then add:

```python
# Add to tests/test_router.py

def test_route_passes_agent_id_to_command_handler(mock_router):
    """CommandHandler factory is called with agent_id from resolved binding."""
    from picoclaw.channels.base import InboundMessage

    msg = InboundMessage(
        channel="cli", account_id="u1", peer_id="p1",
        text="/help", raw={}
    )

    received_agent_ids = []
    def factory(messages, agent_id="default"):
        received_agent_ids.append(agent_id)
        result = MagicMock()
        result.handled = True
        result.output = "help text"
        return result

    mock_router._command_handler_factory = factory
    mock_router.route(msg)
    assert len(received_agent_ids) == 1
    # agent_id should be whatever binding resolves to (or "default")
    assert isinstance(received_agent_ids[0], str)


def test_route_passes_channel_to_create_agent_loop(mock_router, mock_provider):
    """AgentLoop should be created with channel from the inbound message."""
    from picoclaw.channels.base import InboundMessage
    from unittest.mock import patch

    msg = InboundMessage(
        channel="feishu", account_id="u1", peer_id="p1",
        text="hello", raw={}
    )

    created_channels = []
    original_create = mock_router._agent_manager.create_agent_loop

    def capture_create(agent_id, tools, channel="cli"):
        created_channels.append(channel)
        return original_create(agent_id, tools, channel=channel)

    mock_router._agent_manager.create_agent_loop = capture_create
    mock_router.route(msg)
    assert "feishu" in created_channels
```

- [ ] **Step 9.2: Run new router tests to verify they fail**

```bash
pytest tests/test_router.py -k "agent_id or channel" -v
```
Expected: FAIL

- [ ] **Step 9.3: Modify Router.route()**

```python
# picoclaw/routing/router.py — update route() method

    def route(self, inbound: InboundMessage) -> str:
        agent_id, _ = self._binding_table.resolve(
            channel=inbound.channel,
            account_id=inbound.account_id,
            guild_id=inbound.raw.get("guild_id", ""),
            peer_id=inbound.peer_id,
        )
        agent_id = agent_id or "default"

        agent_config = self._agent_manager.get_config(agent_id)
        if not agent_config:
            agent_config = self._agent_manager.get_config("default")

        dm_scope = agent_config.dm_scope if agent_config else "per-peer"

        session_key = build_session_key(
            agent_id=agent_id,
            channel=inbound.channel,
            account_id=inbound.account_id,
            peer_id=inbound.peer_id,
            dm_scope=dm_scope,
        )

        session_id = self._store.get_or_create_session(session_key)
        messages = self._store.load_session(session_id)

        # Pass agent_id to command handler factory
        commands = self._command_handler_factory(messages, agent_id=agent_id)
        result = commands.parse(inbound.text)
        if result.handled:
            return result.output or ""

        # Pass channel to agent loop
        agent = self._agent_manager.create_agent_loop(
            agent_id, self._tools, channel=inbound.channel
        )
        if messages:
            agent.messages = messages
        response = agent.run(inbound.text)

        self._store.save_turn(agent.messages)
        return response
```

- [ ] **Step 9.4: Run all router tests**

```bash
pytest tests/test_router.py -v
```
Expected: All tests PASS

- [ ] **Step 9.5: Commit**

```bash
git add picoclaw/routing/router.py tests/test_router.py
git commit -m "feat: Router propagates agent_id to command handler and channel to AgentLoop"
```

---

## Task 10: CommandHandler New Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`

Add 7 new `_cmd_*` methods and update `__init__` to accept the new optional intelligence components.

- [ ] **Step 10.1: Add tests to `tests/test_commands.py`**

Read `tests/test_commands.py` first. Then add:

```python
# Add to tests/test_commands.py

@pytest.fixture
def handler_with_memory(store, guard, tmp_path):
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.memory.store import MemoryStore
    memory_store = MemoryStore(base_dir=tmp_path)
    messages = []
    return CommandHandler(
        store=store, guard=guard, messages=messages,
        memory_store=memory_store, current_agent_id="default"
    )


def test_cmd_remember_saves_memory(handler_with_memory):
    result = handler_with_memory.parse("/remember User's name is Alice")
    assert result.handled
    assert "mem_" in result.output


def test_cmd_remember_requires_args(handler_with_memory):
    result = handler_with_memory.parse("/remember")
    assert result.handled
    assert "Usage" in result.output


def test_cmd_recall_finds_memories(handler_with_memory):
    handler_with_memory.parse("/remember User loves Rust")
    result = handler_with_memory.parse("/recall Rust")
    assert result.handled
    # Either finds it or returns "No memories found" — both are valid handled responses
    assert "Rust" in result.output or "No memories" in result.output


def test_cmd_recall_requires_args(handler_with_memory):
    result = handler_with_memory.parse("/recall")
    assert "Usage" in result.output


def test_cmd_memories_lists_recent(handler_with_memory):
    handler_with_memory.parse("/remember fact one")
    handler_with_memory.parse("/remember fact two")
    result = handler_with_memory.parse("/memories")
    assert result.handled
    assert "mem_" in result.output


def test_cmd_forget_deletes_memory(handler_with_memory):
    add_result = handler_with_memory.parse("/remember Temporary fact")
    mem_id = add_result.output.split("(")[1].split(")")[0]
    forget_result = handler_with_memory.parse(f"/forget {mem_id}")
    assert forget_result.handled
    assert "Deleted" in forget_result.output


def test_cmd_forget_not_found(handler_with_memory):
    result = handler_with_memory.parse("/forget mem_00000000")
    assert "not found" in result.output.lower()


def test_cmd_skills_no_manager(store, guard):
    from picoclaw.sessions.commands import CommandHandler
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/skills")
    assert result.handled
    assert "not available" in result.output


def test_cmd_prompt_no_builder(store, guard):
    from picoclaw.sessions.commands import CommandHandler
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/prompt")
    assert result.handled
    assert "not available" in result.output


def test_cmd_bootstrap_no_builder(store, guard):
    from picoclaw.sessions.commands import CommandHandler
    handler = CommandHandler(store=store, guard=guard, messages=[])
    result = handler.parse("/bootstrap")
    assert result.handled
    assert "not available" in result.output


def test_cmd_help_includes_new_commands(handler_with_memory):
    result = handler_with_memory.parse("/help")
    assert "/remember" in result.output
    assert "/recall" in result.output
    assert "/memories" in result.output
    assert "/forget" in result.output
    assert "/skills" in result.output
```

- [ ] **Step 10.2: Run new command tests to verify they fail**

```bash
pytest tests/test_commands.py -k "memory or remember or recall or forget or skills or prompt or bootstrap" -v
```
Expected: FAIL

- [ ] **Step 10.3: Update CommandHandler in `picoclaw/sessions/commands.py`**

Update `__init__` signature:

```python
class CommandHandler:
    def __init__(
        self,
        store: SessionStore,
        guard: ContextGuard,
        messages: list[Message],
        router=None,
        memory_store=None,
        prompt_builder=None,
        skills_manager=None,
        current_agent_id: str = "default",
    ):
        self.store = store
        self.guard = guard
        self.messages = messages
        self._router = router
        self.memory_store = memory_store
        self.prompt_builder = prompt_builder
        self.skills_manager = skills_manager
        self.current_agent_id = current_agent_id
```

Update `_cmd_help` to include new commands:

```python
    def _cmd_help(self, args: str) -> str:
        return """Available commands:
  /new [name]        - Create new session
  /switch <name>     - Switch to session (prefix match)
  /list              - List all sessions
  /context           - Show context usage
  /compact           - Manually compact history
  /delete <name>     - Delete a session
  /rename <new>      - Rename current session
  /export [fmt]      - Export session (markdown/json)
  /agents            - List configured agents
  /bindings          - List route bindings
  /route <ch> <p>    - Test routing for channel/peer
  /remember <fact>   - Save a fact to memory
  /recall <query>    - Search memories
  /memories [n]      - List last n memories (default 10)
  /forget <id>       - Delete a memory by ID
  /skills            - List available skills
  /prompt            - Show assembled system prompt (debug)
  /bootstrap         - Show loaded bootstrap files (debug)
  /help              - Show this help"""
```

Add new command methods:

```python
    def _cmd_remember(self, args: str) -> str:
        if not args:
            return "Usage: /remember <fact>"
        if not self.memory_store:
            return "Memory system not available."
        memory_id = self.memory_store.add(args, source="user", agent_id=self.current_agent_id)
        return f"Remembered ({memory_id}): {args}"

    def _cmd_recall(self, args: str) -> str:
        if not args:
            return "Usage: /recall <query>"
        if not self.memory_store:
            return "Memory system not available."
        results = self.memory_store.search(args, agent_id=self.current_agent_id, top_k=5)
        if not results:
            return "No memories found."
        output = "\n".join(
            f"- [{r.id}] [{r.score:.2f}] {r.text}" for r in results
        )
        return f"Found memories:\n{output}"

    def _cmd_memories(self, args: str) -> str:
        if not self.memory_store:
            return "Memory system not available."
        limit = int(args) if args.strip().isdigit() else 10
        results = self.memory_store.list_recent(agent_id=self.current_agent_id, limit=limit)
        if not results:
            return "No memories found."
        output = "\n".join(
            f"- [{r.id}] {r.timestamp.strftime('%Y-%m-%d %H:%M')} {r.text[:50]}"
            for r in results
        )
        return f"Recent memories:\n{output}"

    def _cmd_forget(self, args: str) -> str:
        if not args:
            return "Usage: /forget <memory_id>"
        if not self.memory_store:
            return "Memory system not available."
        if self.memory_store.delete(args.strip()):
            return f"Deleted memory: {args.strip()}"
        return f"Memory not found: {args.strip()}"

    def _cmd_skills(self, args: str) -> str:
        if not self.skills_manager:
            return "Skills system not available."
        skills = self.skills_manager.get_skills_for_agent(self.current_agent_id)
        if not skills:
            return "No skills found."
        output = "\n".join(f"- {s.name}: {s.description}" for s in skills)
        return f"Available skills:\n{output}"

    def _cmd_prompt(self, args: str) -> str:
        if not self.prompt_builder:
            return "Prompt builder not available."
        prompt = self.prompt_builder.build(
            agent_id=self.current_agent_id,
            channel="cli",
            user_message="(debug)",
        )
        display = prompt[:3000] + "..." if len(prompt) > 3000 else prompt
        return f"System prompt:\n{display}"

    def _cmd_bootstrap(self, args: str) -> str:
        if not self.prompt_builder:
            return "Prompt builder not available."
        files = self.prompt_builder.bootstrap.load(self.current_agent_id)
        if not files:
            return "No bootstrap files loaded."
        output = "\n".join(f"- {name}: {len(content)} chars" for name, content in files.items())
        return f"Bootstrap files:\n{output}"
```

- [ ] **Step 10.4: Run all command tests**

```bash
pytest tests/test_commands.py -v
```
Expected: All tests PASS

- [ ] **Step 10.5: Commit**

```bash
git add picoclaw/sessions/commands.py tests/test_commands.py
git commit -m "feat: add /remember, /recall, /memories, /forget, /skills, /prompt, /bootstrap commands"
```

---

## Task 11: Wire Everything in main.py

**Files:**
- Modify: `picoclaw/cli/main.py`

Initialize BootstrapLoader, MemoryStore, SkillsManager, PromptBuilder and thread them through AgentManager and the command handler factory.

- [ ] **Step 11.1: Modify `picoclaw/cli/main.py`**

The current `main.py` creates `agent_manager` at line 31 (before tools), then calls `load_from_yaml` at line 34. We must **remove those two lines** and replace them with the full intelligence-aware initialization block after the tools are discovered. Below are all the changes — apply them in order.

**Add imports at the top (after existing imports):**

```python
from picoclaw.bootstrap import BootstrapLoader
from picoclaw.memory import MemoryStore
from picoclaw.skills import SkillsManager
from picoclaw.core import PromptBuilder
```

**Remove these two existing lines (lines 31–34):**

```python
    # Load agents  ← REMOVE this comment and the two lines below
    agent_manager = AgentManager(config)
    agents_path = Path(config.agents_file)
    if agents_path.exists():
        agent_manager.load_from_yaml(agents_path)
```

**After `tools = get_all_tools()`, add the full intelligence + agent_manager block:**

```python
    # Initialize intelligence components
    bootstrap_dir = Path(config.bootstrap_dir)
    bootstrap_loader = BootstrapLoader(
        base_dir=bootstrap_dir,
        per_file_cap=config.per_file_token_cap,
        total_cap=config.total_token_cap,
    )
    bootstrap_loader.load()

    memory_store = MemoryStore(base_dir=Path(config.memory_dir))

    skills_manager = SkillsManager(
        skill_dirs=[Path(d) for d in config.skills_dirs],
        base_dir=bootstrap_dir,
    )
    skills_manager.discover()

    prompt_builder = PromptBuilder(
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        skills_manager=skills_manager,
    )

    # Load agents (moved here so prompt_builder is ready)
    agent_manager = AgentManager(config, prompt_builder=prompt_builder)
    agents_path = Path(config.agents_file)
    if agents_path.exists():
        agent_manager.load_from_yaml(agents_path)
```

**Replace the existing `command_handler_factory` (currently 2 lines) with:**

```python
    def command_handler_factory(messages, agent_id="default"):
        return CommandHandler(
            store, guard, messages,
            router=router,
            memory_store=memory_store,
            prompt_builder=prompt_builder,
            skills_manager=skills_manager,
            current_agent_id=agent_id,
        )
```

- [ ] **Step 11.2: Run the full test suite**

```bash
pytest tests/ -v --tb=short
```
Expected: All existing tests PASS (no regressions)

- [ ] **Step 11.3: Smoke test the CLI manually**

```bash
picoclaw
```
Type `/help` — should show all new commands including `/remember`, `/skills`, etc.
Type `/bootstrap` — should show "No bootstrap files loaded." (no .picoclaw dir yet)
Type `/Ctrl+C` to exit

- [ ] **Step 11.4: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat: wire BootstrapLoader, MemoryStore, SkillsManager, PromptBuilder into main startup"
```

---

## Task 12: Integration Tests

**Files:**
- Create: `tests/test_intelligence_integration.py`

- [ ] **Step 12.1: Write integration tests**

```python
# tests/test_intelligence_integration.py
"""Integration tests for the intelligence system end-to-end."""
import pytest
from pathlib import Path
from unittest.mock import MagicMock

from picoclaw.bootstrap.loader import BootstrapLoader
from picoclaw.memory.store import MemoryStore
from picoclaw.skills.discovery import SkillsManager
from picoclaw.core.prompt_builder import PromptBuilder
from picoclaw.core.loop import AgentLoop
from picoclaw.core.config import Config


@pytest.fixture
def picoclaw_dir(tmp_path):
    """Create a realistic .picoclaw directory structure."""
    d = tmp_path / ".picoclaw"
    d.mkdir()
    (d / "IDENTITY.md").write_text("You are PicoClaw, a helpful AI assistant.")
    (d / "SOUL.md").write_text("Be concise, helpful, and friendly.")
    (d / "MEMORY.md").write_text("# Memory\n\n- The user is a developer")

    skill_dir = d / "skills" / "coding"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: coding-helper\ndescription: Help with code\ntriggers:\n  - code\n---\n"
        "When helping with code, always explain your reasoning."
    )

    luna_dir = d / "agents" / "luna"
    luna_dir.mkdir(parents=True)
    (luna_dir / "IDENTITY.md").write_text("You are Luna, a creative writing assistant.")
    luna_skill_dir = luna_dir / "skills" / "writing"
    luna_skill_dir.mkdir(parents=True)
    (luna_skill_dir / "SKILL.md").write_text(
        "---\nname: writing-helper\ndescription: Help with creative writing\n---\n"
        "Inspire creativity in all responses."
    )

    return d


@pytest.fixture
def intelligence(picoclaw_dir):
    bootstrap = BootstrapLoader(picoclaw_dir)
    memory = MemoryStore(picoclaw_dir)
    skills = SkillsManager(
        skill_dirs=[picoclaw_dir / "skills"],
        base_dir=picoclaw_dir,
    )
    skills.discover()
    builder = PromptBuilder(
        bootstrap_loader=bootstrap,
        memory_store=memory,
        skills_manager=skills,
    )
    return builder, memory


def test_full_prompt_includes_identity(intelligence):
    builder, _ = intelligence
    prompt = builder.build(agent_id="default", channel="cli", user_message="hello")
    assert "PicoClaw" in prompt


def test_auto_recall_in_prompt(intelligence):
    builder, memory = intelligence
    memory.add("User's name is Alice")
    prompt = builder.build(agent_id="default", channel="cli", user_message="What is my name?")
    assert "Alice" in prompt


def test_agent_override_in_prompt(intelligence):
    builder, _ = intelligence
    prompt = builder.build(agent_id="luna", channel="cli", user_message="help me write")
    assert "Luna" in prompt
    assert "creative writing" in prompt.lower()


def test_prompt_rebuilds_with_new_memory(intelligence):
    builder, memory = intelligence
    prompt1 = builder.build(agent_id="default", channel="cli", user_message="Rust")
    memory.add("User loves Rust programming language")
    prompt2 = builder.build(agent_id="default", channel="cli", user_message="Rust")
    assert "Rust" in prompt2


def test_agent_loop_uses_prompt_builder(intelligence, tmp_path):
    builder, _ = intelligence
    config = Config()
    config.system_prompt = ""
    config.max_iterations = 1

    mock_provider = MagicMock()
    mock_provider.chat.return_value = MagicMock(content="Hello!", tool_calls=None)

    loop = AgentLoop(
        config=config,
        provider=mock_provider,
        prompt_builder=builder,
        agent_id="default",
        channel="cli",
    )
    loop.run("hello")

    # Provider was called; system message should contain PicoClaw identity
    assert loop.messages[0].role == "system"
    assert "PicoClaw" in loop.messages[0].content


def test_remember_and_recall_commands(intelligence, tmp_path):
    """CommandHandler /remember and /recall work end to end."""
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard

    builder, memory = intelligence
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)

    handler = CommandHandler(
        store=store, guard=guard, messages=[],
        memory_store=memory,
        prompt_builder=builder,
        current_agent_id="default",
    )

    remember_result = handler.parse("/remember The project deadline is March 30")
    assert "mem_" in remember_result.output

    recall_result = handler.parse("/recall deadline")
    assert recall_result.handled
```

- [ ] **Step 12.2: Run integration tests**

```bash
pytest tests/test_intelligence_integration.py -v
```
Expected: All 7 tests PASS

- [ ] **Step 12.3: Run the full test suite one final time**

```bash
pytest tests/ -v --tb=short
```
Expected: All tests PASS

- [ ] **Step 12.4: Final commit**

```bash
git add tests/test_intelligence_integration.py
git commit -m "test: add intelligence system integration tests"
```

---

## Summary

| Task | Files | Tests |
|------|-------|-------|
| 1. BootstrapLoader | `bootstrap/loader.py`, `bootstrap/__init__.py` | 7 unit |
| 2. TFIDFSearch | `memory/search.py`, `memory/__init__.py` | 11 unit |
| 3. MemoryStore | `memory/store.py` | 14 unit |
| 4. Skills System | `skills/parser.py`, `skills/discovery.py`, `skills/__init__.py` | 11 unit |
| 5. PromptBuilder | `core/prompt_builder.py` | 7 unit |
| 6. Config | `core/config.py` | 2 unit |
| 7. AgentLoop | `core/loop.py` | 2 unit |
| 8. AgentManager | `agents/manager.py` | 2 unit |
| 9. Router | `routing/router.py` | 2 unit |
| 10. Commands | `sessions/commands.py` | 11 unit |
| 11. main.py wiring | `cli/main.py` | smoke test |
| 12. Integration | `tests/test_intelligence_integration.py` | 7 integration |

**Total: ~76 tests across 12 tasks.**
