from pathlib import Path

from picoclaw.tools.base import SafetyLevel
from picoclaw.tools.decorator import tool


@tool(safety=SafetyLevel.SAFE)
def read_file(path: str) -> str:
    """Read the contents of a file."""
    try:
        return Path(path).read_text()
    except FileNotFoundError:
        return f"Error: File not found: {path}"
    except Exception as e:
        return f"Error reading file: {e}"


@tool(safety=SafetyLevel.MODERATE)
def write_file(path: str, content: str) -> str:
    """Write content to a file, creating it if it doesn't exist."""
    try:
        Path(path).write_text(content)
        return f"Successfully wrote to {path}"
    except Exception as e:
        return f"Error writing file: {e}"


@tool(safety=SafetyLevel.MODERATE)
def edit_file(path: str, old_string: str, new_string: str) -> str:
    """Replace old_string with new_string in a file."""
    try:
        p = Path(path)
        content = p.read_text()
        if old_string not in content:
            return f"Error: '{old_string}' not found in {path}"
        new_content = content.replace(old_string, new_string, 1)
        p.write_text(new_content)
        return f"Successfully edited {path}"
    except FileNotFoundError:
        return f"Error: File not found: {path}"
    except Exception as e:
        return f"Error editing file: {e}"


@tool(safety=SafetyLevel.SAFE)
def list_directory(path: str = ".") -> str:
    """List contents of a directory."""
    try:
        p = Path(path)
        if not p.exists():
            return f"Error: Directory not found: {path}"
        if not p.is_dir():
            return f"Error: Not a directory: {path}"

        entries = []
        for item in sorted(p.iterdir()):
            prefix = "[DIR]" if item.is_dir() else "[FILE]"
            entries.append(f"{prefix} {item.name}")

        return "\n".join(entries) if entries else "(empty directory)"
    except Exception as e:
        return f"Error listing directory: {e}"
