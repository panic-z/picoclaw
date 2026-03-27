"""Integration tests: verify default bootstrap files load and layer correctly."""
import shutil
from pathlib import Path

import pytest

from picoclaw.bootstrap.loader import BootstrapLoader


@pytest.fixture
def bootstrap_dir(tmp_path):
    """Mirror the real .picoclaw/ structure using the actual content files."""
    real = Path(".picoclaw")
    if not real.exists():
        pytest.skip(".picoclaw/ directory not found — run from repo root")

    dest = tmp_path / ".picoclaw"
    shutil.copytree(real, dest, ignore=shutil.ignore_patterns(
        "sessions", "delivery", "logs", "cron-runs.jsonl", "*.jsonl",
    ))
    return dest


def test_global_identity_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("IDENTITY.md")
    assert content is not None, "Global IDENTITY.md should exist"
    assert "PicoClaw" in content, "Global identity should mention PicoClaw"


def test_global_tools_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("TOOLS.md")
    assert content is not None, "Global TOOLS.md should exist"
    for tool in ("shell", "files", "web", "workspace", "scheduling"):
        assert tool in content, f"TOOLS.md should document the '{tool}' tool"


def test_global_bootstrap_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("BOOTSTRAP.md")
    assert content is not None, "Global BOOTSTRAP.md should exist"


def test_luna_identity_overrides_global(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    global_identity = loader.get("IDENTITY.md", None)
    luna_identity = loader.get("IDENTITY.md", "luna")
    assert luna_identity is not None, "Luna IDENTITY.md should exist"
    assert luna_identity != global_identity, "Luna identity should override global"
    assert "Luna" in luna_identity, "Luna identity should name her"


def test_luna_soul_exists(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    soul = loader.get("SOUL.md", "luna")
    assert soul is not None, "Luna SOUL.md should exist"


def test_luna_uses_global_tools(bootstrap_dir):
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    global_tools = loader.get("TOOLS.md", None)
    luna_tools = loader.get("TOOLS.md", "luna")
    assert global_tools is not None, "Global TOOLS.md must exist for this test to be meaningful"
    assert luna_tools == global_tools, "Luna should inherit global TOOLS.md unchanged"


def test_global_tools_returned_for_none_agent(bootstrap_dir):
    """Passing agent_id=None exercises the true global code path (cache_key='__global__')."""
    loader = BootstrapLoader(base_dir=bootstrap_dir)
    content = loader.get("TOOLS.md", None)
    assert content is not None, "Global TOOLS.md should be returned for agent_id=None"
