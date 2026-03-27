import logging
import threading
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
        self.base_dir = base_dir
        self._lock = threading.Lock()
        self._skills: dict[str, Skill] = {}
        self._discovered = False

    def discover(self) -> list[Skill]:
        """Scan configured directories recursively for SKILL.md files.

        Later directories in skill_dirs override earlier ones (by name).
        """
        with self._lock:
            self._skills.clear()
            for skill_dir in self.skill_dirs:
                if not skill_dir.exists():
                    continue
                for path in sorted(skill_dir.rglob("SKILL.md")):
                    skill = parse_skill(path)
                    if skill:
                        self._skills[skill.name] = skill
            self._discovered = True
            return list(self._skills.values())

    def _ensure_discovered(self) -> None:
        """Ensure skills have been discovered. Thread-safe."""
        # Double-checked locking pattern
        if self._discovered:
            return
        with self._lock:
            if not self._discovered:
                for skill_dir in self.skill_dirs:
                    if not skill_dir.exists():
                        continue
                    for path in sorted(skill_dir.rglob("SKILL.md")):
                        skill = parse_skill(path)
                        if skill:
                            self._skills[skill.name] = skill
                self._discovered = True

    def get_skills_for_agent(
        self,
        agent_id: str | None = None,
    ) -> list[Skill]:
        """Get all skills, including agent-specific ones merged in."""
        self._ensure_discovered()
        
        with self._lock:
            skills = dict(self._skills)

        if agent_id and self.base_dir:
            agent_skill_dir = self.base_dir / "agents" / agent_id / "skills"
            if agent_skill_dir.exists():
                for path in sorted(agent_skill_dir.rglob("SKILL.md")):
                    skill = parse_skill(path)
                    if skill:
                        skills[skill.name] = skill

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
