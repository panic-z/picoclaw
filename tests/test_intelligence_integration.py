"""Integration tests for the intelligence system end-to-end."""
import json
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


def test_agent_loop_uses_prompt_builder(intelligence):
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
    assert remember_result.handled
    assert "mem_" in remember_result.output

    recall_result = handler.parse("/recall deadline")
    assert recall_result.handled


def test_skills_command_lists_discovered_skills(intelligence, tmp_path):
    """CommandHandler /skills lists skills from the skills manager."""
    from picoclaw.sessions.commands import CommandHandler
    from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard
    from picoclaw.skills.discovery import SkillsManager

    builder, memory = intelligence
    # Use the builder's skills_manager (which has coding-helper discovered)
    skills = builder.skills

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    store = SessionStore(sessions_dir)
    counter = TokenCounter("anthropic", "claude-sonnet-4-20250514")
    guard = ContextGuard(counter, None)

    handler = CommandHandler(
        store=store, guard=guard, messages=[],
        memory_store=memory,
        prompt_builder=builder,
        skills_manager=skills,
        current_agent_id="default",
    )

    result = handler.parse("/skills")
    assert result.handled
    assert "coding-helper" in result.output
