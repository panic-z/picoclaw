from __future__ import annotations

import logging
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
        memory_top_k: int = 3,
        memory_decay_rate: float = 0.01,
        tone_engine=None,
    ):
        self.bootstrap = bootstrap_loader
        self.memory = memory_store
        self.skills = skills_manager
        self.memory_top_k = memory_top_k
        self.memory_decay_rate = memory_decay_rate
        self.tone_engine = tone_engine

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
            mode: "full" includes all layers; "minimal" skips soul/memory/skills.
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

        # Layer 8: Adaptive interaction context (when tone_engine provided)
        if mode == "full" and self.tone_engine is not None:
            try:
                tone_section = self.tone_engine.build_context_section(channel)
                if tone_section:
                    sections.append(tone_section)
            except Exception:
                logging.getLogger(__name__).warning(
                    "tone_engine.build_context_section failed; skipping Layer 8", exc_info=True
                )

        sections.append(f"You are responding via {channel}.")

        return "\n\n".join(sections)

    def _build_memory_section(
        self,
        agent_id: str,
        user_message: str,
    ) -> str:
        parts = []

        evergreen = self.memory.load_evergreen(agent_id)
        if evergreen:
            parts.append(f"### Evergreen\n{evergreen}")

        recalled = self.memory.search(
            user_message, agent_id,
            top_k=self.memory_top_k,
            decay_rate=self.memory_decay_rate,
        )
        if recalled:
            recalled_text = "\n".join(f"- {r.text}" for r in recalled)
            parts.append(f"### Recalled\n{recalled_text}")

        return "\n\n".join(parts)

    def _build_runtime_context(self, agent_id: str) -> str:
        from datetime import datetime
        return f"Agent: {agent_id} | Time: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
