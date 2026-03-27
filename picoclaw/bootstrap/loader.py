import threading
from pathlib import Path
import logging

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """Estimate token count. Words * 1.3 approximates most tokenizers."""
    return int(len(text.split()) * 1.3)


def _truncate_to_tokens(text: str, cap: int) -> str:
    """Truncate text to approximately cap tokens, preserving line structure."""
    if estimate_tokens(text) <= cap:
        return text
    word_limit = int(cap / 1.3)
    words_seen = 0
    output_lines = []
    for line in text.splitlines():
        line_words = line.split()
        if words_seen + len(line_words) > word_limit:
            remaining = word_limit - words_seen
            if remaining > 0:
                output_lines.append(" ".join(line_words[:remaining]))
            break
        output_lines.append(line)
        words_seen += len(line_words)
    return "\n".join(output_lines)


class BootstrapLoader:
    """Load bootstrap files with hierarchical overrides and token caps."""

    BOOTSTRAP_FILES = [
        "IDENTITY.md",
        "SOUL.md",
        "TOOLS.md",
        "MEMORY.md",
        "BOOTSTRAP.md",
        "USER.md",
    ]

    def __init__(
        self,
        base_dir: Path,
        per_file_cap: int = 20000,
        total_cap: int = 150000,
    ):
        self.base_dir = base_dir
        self.per_file_cap = per_file_cap
        self.total_cap = total_cap
        self._lock = threading.Lock()
        self._cache: dict[str, dict[str, str]] = {}

    def load(self, agent_id: str | None = None) -> dict[str, str]:
        """Load bootstrap files, merging global + agent-specific."""
        cache_key = agent_id or "__global__"
        
        with self._lock:
            if cache_key in self._cache:
                return dict(self._cache[cache_key])

        files: dict[str, str] = {}

        if self.base_dir.exists():
            for filename in self.BOOTSTRAP_FILES:
                path = self.base_dir / filename
                if path.exists():
                    try:
                        content = path.read_text(encoding="utf-8")
                        files[filename] = _truncate_to_tokens(content, self.per_file_cap)
                    except OSError as e:
                        logger.warning("Failed to read %s: %s", path, e)

        if agent_id:
            agent_dir = self.base_dir / "agents" / agent_id
            if agent_dir.exists():
                for filename in self.BOOTSTRAP_FILES:
                    path = agent_dir / filename
                    if path.exists():
                        try:
                            content = path.read_text(encoding="utf-8")
                            files[filename] = _truncate_to_tokens(content, self.per_file_cap)
                        except OSError as e:
                            logger.warning("Failed to read %s: %s", path, e)

        # Enforce total cap
        total = sum(estimate_tokens(c) for c in files.values())
        if total > self.total_cap:
            result: dict[str, str] = {}
            running = 0
            for filename in self.BOOTSTRAP_FILES:
                if filename not in files:
                    continue
                tokens = estimate_tokens(files[filename])
                if running + tokens <= self.total_cap:
                    result[filename] = files[filename]
                    running += tokens
                else:
                    remaining = self.total_cap - running
                    if remaining > 0:
                        result[filename] = _truncate_to_tokens(files[filename], remaining)
                    break
            files = result

        with self._lock:
            self._cache[cache_key] = files
            return dict(files)

    def get(self, filename: str, agent_id: str | None = None) -> str | None:
        """Get a specific bootstrap file content."""
        return self.load(agent_id).get(filename)

    def reload(self) -> None:
        """Clear cache so next load() re-reads from disk."""
        with self._lock:
            self._cache.clear()
