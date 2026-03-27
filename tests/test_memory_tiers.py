"""Tests for layered memory tiers with decay and consolidation."""
import json
from datetime import datetime

import pytest

from picoclaw.memory.store import MemoryStore
from picoclaw.memory.consolidation import MemoryConsolidator


@pytest.fixture
def store(tmp_path):
    return MemoryStore(base_dir=tmp_path)


# ── Tier field in MemoryResult and storage ─────────────────────────────────────

def test_add_with_tier(store, tmp_path):
    """add() with tier='episodic' routes to the episodic file, not the daily file."""
    mem_id = store.add("User prefers dark mode", tier="episodic")
    episodic_dir = tmp_path / "memory" / "episodic"
    assert episodic_dir.exists(), "episodic dir should be created"
    files = list(episodic_dir.glob("*.jsonl"))
    assert len(files) == 1
    data = json.loads(files[0].read_text().strip())
    assert data["tier"] == "episodic"
    assert data["id"] == mem_id
    # daily dir must NOT contain an episodic-tier entry
    daily_dir = tmp_path / "memory" / "daily"
    if daily_dir.exists():
        for f in daily_dir.glob("*.jsonl"):
            for line in f.read_text().splitlines():
                if line.strip():
                    assert json.loads(line).get("id") != mem_id


def test_default_tier_working(store, tmp_path):
    """Entries without a tier field (legacy) default to 'working' in MemoryResult."""
    today = datetime.now().strftime("%Y-%m-%d")
    daily_file = tmp_path / "memory" / "daily"
    daily_file.mkdir(parents=True, exist_ok=True)
    legacy_entry = {
        "id": "mem_legacy01",
        "timestamp": datetime.now().isoformat(),
        "text": "Legacy memory without tier",
        "source": "user",
        "agent_id": None,
    }
    (daily_file / f"{today}.jsonl").write_text(json.dumps(legacy_entry) + "\n")

    results = store.list_recent(limit=5)
    assert len(results) == 1
    assert results[0].tier == "working"
    assert results[0].access_count == 0


def test_add_returns_result_with_tier(store):
    """MemoryResult from list_recent includes tier and access_count fields."""
    store.add("fact with tier", tier="working")
    results = store.list_recent(limit=1)
    assert len(results) == 1
    assert results[0].tier == "working"
    assert results[0].access_count == 0


# ── Episodic storage ───────────────────────────────────────────────────────────

def test_add_episodic(store, tmp_path):
    """add_episodic() writes to memory/episodic/YYYY-Www.jsonl."""
    mem_id = store.add_episodic("Weekly recap fact", source="agent")
    episodic_dir = tmp_path / "memory" / "episodic"
    assert episodic_dir.exists()
    files = list(episodic_dir.glob("*.jsonl"))
    assert len(files) == 1
    week_str = datetime.now().strftime("%G-W%V")
    assert files[0].name == f"{week_str}.jsonl"
    data = json.loads(files[0].read_text().strip())
    assert data["id"] == mem_id
    assert data["tier"] == "episodic"
    assert data["text"] == "Weekly recap fact"


def test_load_episodic_entries(store, tmp_path):
    """_load_episodic_entries() loads entries from the episodic folder."""
    store.add_episodic("episodic fact 1")
    store.add_episodic("episodic fact 2")
    entries = store._load_episodic_entries()
    assert len(entries) == 2
    texts = {e["text"] for e in entries}
    assert "episodic fact 1" in texts
    assert "episodic fact 2" in texts


def test_search_includes_episodic(store):
    """search() returns results from both daily and episodic entries."""
    store.add("daily memory about python", tier="working")
    store.add_episodic("episodic memory about python coding")

    results = store.search("python")
    texts = [r.text for r in results]
    assert any("daily" in t for t in texts)
    assert any("episodic" in t for t in texts)


# ── Profile storage ────────────────────────────────────────────────────────────

def test_add_profile(store, tmp_path):
    """add_profile() appends a markdown bullet to PROFILE.md."""
    store.add_profile("User is an expert Python developer")
    profile_path = tmp_path / "PROFILE.md"
    assert profile_path.exists()
    content = profile_path.read_text()
    assert "User is an expert Python developer" in content
    assert content.strip().startswith("-")


def test_add_profile_multiple(store, tmp_path):
    """Multiple add_profile() calls append multiple bullets."""
    store.add_profile("fact one")
    store.add_profile("fact two")
    content = (tmp_path / "PROFILE.md").read_text()
    assert "fact one" in content
    assert "fact two" in content
    assert content.count("- ") >= 2


def test_load_profile(store, tmp_path):
    """load_profile() returns PROFILE.md content or empty string."""
    assert store.load_profile() == ""
    store.add_profile("User loves testing")
    content = store.load_profile()
    assert "User loves testing" in content


# ── Consolidation: daily heuristic ────────────────────────────────────────────

def test_consolidation_daily_no_llm(store):
    """MemoryConsolidator.run_daily() works without an llm_client."""
    consolidator = MemoryConsolidator(store)
    count = consolidator.run_daily()
    assert isinstance(count, int)
    assert count >= 0


def test_consolidation_daily_heuristic(tmp_path):
    """Working memories with access_count>=1 get promoted to episodic."""
    store = MemoryStore(base_dir=tmp_path)

    # Add two memories; simulate access_count>=1 by using _mark_accessed
    id1 = store.add("Important user preference", tier="working")
    store.add("Trivial passing thought", tier="working")

    # Simulate that id1 was accessed at least once
    store._mark_accessed(id1)

    consolidator = MemoryConsolidator(store)
    count = consolidator.run_daily()
    assert count >= 1

    # id1 should now appear in episodic
    episodic = store._load_episodic_entries()
    episodic_texts = [e["text"] for e in episodic]
    assert "Important user preference" in episodic_texts


def test_consolidation_daily_heuristic_no_access(tmp_path):
    """Working memories with access_count==0 are NOT promoted."""
    store = MemoryStore(base_dir=tmp_path)
    store.add("never accessed fact", tier="working")

    consolidator = MemoryConsolidator(store)
    count = consolidator.run_daily()
    assert count == 0
    assert store._load_episodic_entries() == []


# ── Consolidation: weekly heuristic ───────────────────────────────────────────

def test_consolidation_weekly_heuristic(tmp_path):
    """Episodic memories with access_count>=2 get promoted to PROFILE.md."""
    store = MemoryStore(base_dir=tmp_path)

    id1 = store.add_episodic("Core user preference repeatedly seen")
    # Simulate 2 accesses
    store._mark_accessed(id1)
    store._mark_accessed(id1)

    id2 = store.add_episodic("Seen only once")
    store._mark_accessed(id2)

    consolidator = MemoryConsolidator(store)
    count = consolidator.run_weekly()
    assert count >= 1

    profile = store.load_profile()
    assert "Core user preference repeatedly seen" in profile


def test_consolidation_weekly_low_access_not_promoted(tmp_path):
    """Episodic memories with access_count<2 are not promoted to profile."""
    store = MemoryStore(base_dir=tmp_path)
    store.add_episodic("Rarely seen episodic fact")
    # access_count stays at 0

    consolidator = MemoryConsolidator(store)
    count = consolidator.run_weekly()
    assert count == 0
    assert store.load_profile() == ""
