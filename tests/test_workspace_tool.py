# tests/test_workspace_tool.py
import pytest
from unittest.mock import MagicMock


@pytest.fixture
def workspace_ctrl(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    return WorkspaceController(None, None, None, bootstrap_dir, skills_dir)


def test_patch_section_replaces_existing():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\n## Prefs\n\nold text\n\n## Other\n\nother content"
    result = _patch_section(content, "Prefs", "new text")
    assert "new text" in result
    assert "old text" not in result
    assert "## Other" in result
    assert "other content" in result


def test_patch_section_appends_when_missing():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\nsome content"
    result = _patch_section(content, "NewSection", "added body")
    assert "## NewSection" in result
    assert "added body" in result
    assert "some content" in result


def test_patch_section_heading_at_eof():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "# Title\n\n## Last\n\nold"
    result = _patch_section(content, "Last", "new")
    assert "new" in result
    assert "old" not in result


def test_patch_section_preserves_trailing_newline():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "## Section\n\nold content\n"
    result = _patch_section(content, "Section", "new content")
    assert result.endswith("\n")
    assert "new content" in result


def test_patch_section_no_double_blank():
    from picoclaw.tools.builtin.workspace import _patch_section
    content = "## Section\n\nold\n\n## Next\n\nbody"
    result = _patch_section(content, "Section", "new")
    # There should not be more than one blank line between heading and body
    assert "\n\n\n" not in result


def test_resolve_path_rejects_traversal(workspace_ctrl):
    result = workspace_ctrl.dispatch("read", {"file": "../../../etc/passwd"})
    assert "error" in result.lower()


def test_resolve_path_rejects_absolute(workspace_ctrl):
    result = workspace_ctrl.dispatch("read", {"file": "/etc/passwd"})
    assert "error" in result.lower()


def test_resolve_skill_path_valid(workspace_ctrl):
    result = workspace_ctrl.dispatch("read", {"file": "skills/my-skill/SKILL.md"})
    # Should NOT return an error about invalid path — file just doesn't exist yet
    assert "escapes" not in result.lower()
    assert "not a managed" not in result.lower()


def test_resolve_skill_path_invalid_format(workspace_ctrl):
    result = workspace_ctrl.dispatch("read", {"file": "skills/my-skill/wrong.md"})
    assert "error" in result.lower()


def test_read_existing_bootstrap_file(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "IDENTITY.md").write_text("You are PicoClaw.")
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "IDENTITY.md"})
    assert "You are PicoClaw." in result

def test_read_heartbeat_delegates_to_service(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    from unittest.mock import MagicMock
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    hb = MagicMock()
    hb.get_status.return_value = {"instruction": "Be helpful."}
    ctrl = WorkspaceController(None, None, hb, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "HEARTBEAT.md"})
    assert "Be helpful." in result
    hb.get_status.assert_called_once()

def test_read_missing_file_returns_not_exists(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("read", {"file": "SOUL.md"})
    assert "does not exist" in result

def test_list_shows_existing_and_missing(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "IDENTITY.md").write_text("x")
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("list", {})
    assert "[exists] IDENTITY.md" in result
    assert "[missing] SOUL.md" in result


def test_write_creates_file_atomically(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    loader = MagicMock()
    skills = MagicMock()
    ctrl = WorkspaceController(loader, skills, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("write", {"file": "IDENTITY.md", "content": "You are PicoClaw."})
    assert "written" in result.lower() or "success" in result.lower()
    assert (bootstrap_dir / "IDENTITY.md").read_text() == "You are PicoClaw."
    loader.reload.assert_called_once()
    skills.discover.assert_called_once()

def test_write_per_agent(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("write", {"file": "SOUL.md", "content": "Friendly tone.", "agent_id": "bot1"})
    expected = bootstrap_dir / "agents" / "bot1" / "SOUL.md"
    assert expected.read_text() == "Friendly tone."

def test_append_adds_to_existing(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "USER.md").write_text("Name: Alice\n")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("append", {"file": "USER.md", "content": "Timezone: UTC"})
    content = (bootstrap_dir / "USER.md").read_text()
    assert "Name: Alice" in content
    assert "Timezone: UTC" in content

def test_patch_section_action(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "USER.md").write_text("# User\n\n## Prefs\n\nold\n\n## Other\n\nkeep")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("patch_section", {"file": "USER.md", "heading": "Prefs", "content": "new"})
    content = (bootstrap_dir / "USER.md").read_text()
    assert "new" in content
    assert "old" not in content
    assert "keep" in content

def test_delete_removes_file(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    p = bootstrap_dir / "MEMORY.md"
    p.write_text("stuff")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("delete", {"file": "MEMORY.md"})
    assert not p.exists()

def test_delete_skill_removes_dir_if_empty(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    skill_dir = skills_dir / "my-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("skill content")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, skills_dir)
    ctrl.dispatch("delete", {"file": "skills/my-skill/SKILL.md"})
    assert not skill_dir.exists()


def test_workspace_tool_returns_error_when_uninitialised():
    import picoclaw.tools.builtin.workspace as ws
    ws._controller = None
    result = ws.workspace("list", {})
    assert "not initialized" in result.lower()


def test_workspace_tool_in_registry():
    import picoclaw.tools.registry as reg
    from picoclaw.tools.registry import discover_tools, get_all_tools
    reg._BUILTIN_TOOLS = []  # ensure fresh scan
    discover_tools(force=True)
    names = [t.name for t in get_all_tools()]
    assert "workspace" in names


def test_resolve_rejects_agent_id_with_slash(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, skills_dir)
    result = ctrl.dispatch("read", {"file": "IDENTITY.md", "agent_id": "foo/../../etc"})
    assert "error" in result.lower()


def test_resolve_rejects_agent_id_with_dotdot(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, skills_dir)
    result = ctrl.dispatch("read", {"file": "IDENTITY.md", "agent_id": "../../evil"})
    assert "error" in result.lower()


def test_resolve_rejects_empty_skill_name(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    skills_dir = tmp_path / "skills"
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, skills_dir)
    result = ctrl.dispatch("read", {"file": "skills//SKILL.md"})
    assert "error" in result.lower()


def test_append_to_new_file_no_leading_newlines(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    ctrl.dispatch("append", {"file": "USER.md", "content": "Name: Alice"})
    content = (bootstrap_dir / "USER.md").read_text()
    assert not content.startswith("\n")
    assert "Name: Alice" in content


def test_patch_section_empty_content_no_leading_newline():
    from picoclaw.tools.builtin.workspace import _patch_section
    result = _patch_section("", "Prefs", "value")
    assert not result.startswith("\n"), f"Got: {repr(result)}"
    assert "## Prefs" in result
    assert "value" in result


def test_patch_section_action_reports_updated_case_insensitive(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    # File has lowercase heading; action passes Title-case heading
    (bootstrap_dir / "USER.md").write_text("# User\n\n## preferences\n\nold\n")
    ctrl = WorkspaceController(MagicMock(), MagicMock(), None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("patch_section", {"file": "USER.md", "heading": "Preferences", "content": "new"})
    assert "updated" in result.lower(), f"Expected 'updated' but got: {result}"
    assert "added" not in result.lower()


def test_list_rejects_traversal_agent_id(tmp_path):
    from picoclaw.tools.builtin.workspace import WorkspaceController
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir()
    ctrl = WorkspaceController(None, None, None, bootstrap_dir, tmp_path / "skills")
    result = ctrl.dispatch("list", {"agent_id": "../../etc"})
    assert "error" in result.lower()

