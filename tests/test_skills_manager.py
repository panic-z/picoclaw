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
    assert skill.triggers == []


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


def test_build_skills_block_format(tmp_path):
    """Verify the structural format of the skills block."""
    skill_dir = tmp_path / "coding"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: test-skill\ndescription: Test description\n---\nSkill content here."
    )
    manager = SkillsManager(skill_dirs=[tmp_path])
    manager.discover()
    block = manager.build_skills_block()
    assert "### test-skill" in block
    assert "**Test description**" in block
    assert "Skill content here." in block
