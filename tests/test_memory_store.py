import pytest
from datetime import datetime
from pathlib import Path
from picoclaw.memory.store import MemoryStore, MemoryResult


@pytest.fixture
def store(tmp_path):
    return MemoryStore(base_dir=tmp_path)


@pytest.fixture
def store_with_memories(tmp_path):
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


def test_search_applies_time_decay(tmp_path):
    """Newer memories should score higher than older ones with same content."""
    import json
    from datetime import timedelta
    store = MemoryStore(base_dir=tmp_path)

    # Write an "old" memory directly to a past daily file
    old_date = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    old_dir = tmp_path / "memory" / "daily"
    old_dir.mkdir(parents=True, exist_ok=True)
    old_entry = {
        "id": "mem_oldfact1",
        "timestamp": (datetime.now() - timedelta(days=30)).isoformat(),
        "text": "User loves Python programming",
        "source": "user",
        "agent_id": None,
    }
    (old_dir / f"{old_date}.jsonl").write_text(json.dumps(old_entry) + "\n")

    # Add a fresh memory with similar content
    store.add("User loves Python programming")

    results = store.search("Python programming", top_k=2)
    assert len(results) == 2
    # Newer memory (index 0 after sorting by decay) should score >= older one
    # Both have same text, but newer one has less decay applied
    scores = {r.id: r.score for r in results}
    assert scores["mem_oldfact1"] < scores[next(k for k in scores if k != "mem_oldfact1")]


def test_search_returns_diverse_results(tmp_path):
    """MMR should prefer a diverse result over a near-duplicate."""
    store = MemoryStore(base_dir=tmp_path)
    # Add three near-identical memories
    store.add("User likes Python")
    store.add("User likes Python")
    store.add("User likes Python")
    # Add one distinct memory
    store.add("User's favourite food is sushi")

    results = store.search("User preferences", top_k=2)
    texts = [r.text for r in results]
    # The distinct memory should appear (MMR diversity)
    assert any("sushi" in t for t in texts)
