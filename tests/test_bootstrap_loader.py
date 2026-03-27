import pytest
from pathlib import Path
from picoclaw.bootstrap.loader import BootstrapLoader


@pytest.fixture
def base_dir(tmp_path):
    (tmp_path / "IDENTITY.md").write_text("You are a helpful assistant.")
    (tmp_path / "SOUL.md").write_text("Be kind and concise.")
    (tmp_path / "TOOLS.md").write_text("Use tools wisely.")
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
    assert files["IDENTITY.md"] == "You are Luna, a creative assistant."
    assert files["SOUL.md"] == "Be kind and concise."


def test_get_returns_file_content(base_dir):
    loader = BootstrapLoader(base_dir)
    assert loader.get("IDENTITY.md") == "You are a helpful assistant."
    assert loader.get("IDENTITY.md", agent_id="luna") == "You are Luna, a creative assistant."
    assert loader.get("MISSING.md") is None


def test_per_file_token_cap(tmp_path):
    words = " ".join([f"word{i}" for i in range(100)])
    (tmp_path / "IDENTITY.md").write_text(words)
    loader = BootstrapLoader(tmp_path, per_file_cap=50)
    files = loader.load()
    content = files["IDENTITY.md"]
    estimated = int(len(content.split()) * 1.3)
    assert estimated <= 50


def test_total_token_cap(tmp_path):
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
    (base_dir / "SOUL.md").write_text("Updated personality.")
    loader.reload()
    files = loader.load()
    assert files["SOUL.md"] == "Updated personality."


def test_missing_base_dir(tmp_path):
    loader = BootstrapLoader(tmp_path / "nonexistent")
    files = loader.load()
    assert files == {}
