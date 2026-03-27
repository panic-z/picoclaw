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

    Returns None if file doesn't exist, has no frontmatter (must start with ---),
    is missing the required 'name' field, or has invalid YAML syntax.
    Logs a warning for malformed files but does not raise.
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

    if not isinstance(meta, dict):
        logger.warning("YAML frontmatter is not a mapping in %s", path)
        return None

    name = meta.get("name")
    if not name:
        logger.warning("Missing required 'name' field in %s", path)
        return None

    raw_triggers = meta.get("triggers")
    if isinstance(raw_triggers, str):
        triggers = [raw_triggers]
    elif isinstance(raw_triggers, list):
        triggers = raw_triggers
    else:
        triggers = []

    return Skill(
        name=str(name),
        description=str(meta.get("description", "")),
        triggers=triggers,
        content=content,
        path=path,
    )
