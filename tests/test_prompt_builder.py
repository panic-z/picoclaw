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


def test_build_full_includes_all_8_layers(base_dir):
    memory_store = MagicMock()
    memory_store.load_evergreen.return_value = "- User prefers Python"
    memory_store.search.return_value = []
    bootstrap = BootstrapLoader(base_dir)
    skills = SkillsManager(skill_dirs=[base_dir / "skills"], base_dir=base_dir)
    skills.discover()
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
    assert "Be concise." not in prompt
    assert "coding" not in prompt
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
