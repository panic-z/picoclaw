# tests/test_builtin_tools.py
import tempfile
import os

from picoclaw.tools.builtin.shell import shell
from picoclaw.tools.base import FunctionTool, SafetyLevel


def test_shell_tool_exists():
    assert isinstance(shell, FunctionTool)
    assert shell.name == "shell"
    assert shell.safety_level == SafetyLevel.DANGEROUS


def test_shell_tool_execute():
    result = shell.execute(command="echo hello")
    assert "hello" in result


# File tools tests
from picoclaw.tools.builtin.files import read_file, write_file, edit_file, list_directory


def test_file_tools_exist():
    assert isinstance(read_file, FunctionTool)
    assert isinstance(write_file, FunctionTool)
    assert isinstance(edit_file, FunctionTool)
    assert isinstance(list_directory, FunctionTool)

    assert read_file.safety_level == SafetyLevel.SAFE
    assert write_file.safety_level == SafetyLevel.MODERATE
    assert edit_file.safety_level == SafetyLevel.MODERATE
    assert list_directory.safety_level == SafetyLevel.SAFE


def test_read_write_file():
    with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
        f.write("test content")
        path = f.name

    try:
        result = read_file.execute(path=path)
        assert "test content" in result

        write_file.execute(path=path, content="new content")
        result = read_file.execute(path=path)
        assert "new content" in result
    finally:
        os.unlink(path)


def test_edit_file():
    with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
        f.write("hello world")
        path = f.name

    try:
        edit_file.execute(path=path, old_string="world", new_string="universe")
        result = read_file.execute(path=path)
        assert "hello universe" in result
    finally:
        os.unlink(path)


def test_list_directory():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create some files
        open(os.path.join(tmpdir, "file1.txt"), 'w').close()
        open(os.path.join(tmpdir, "file2.py"), 'w').close()

        result = list_directory.execute(path=tmpdir)
        assert "file1.txt" in result
        assert "file2.py" in result


# Web tools tests
from picoclaw.tools.builtin.web import fetch_url, web_search


def test_web_tools_exist():
    assert isinstance(fetch_url, FunctionTool)
    assert isinstance(web_search, FunctionTool)

    assert fetch_url.safety_level == SafetyLevel.SAFE
    assert web_search.safety_level == SafetyLevel.SAFE


def test_fetch_url():
    result = fetch_url.execute(url="https://httpbin.org/get")
    assert "httpbin" in result.lower() or "origin" in result.lower()


def test_web_search_placeholder():
    result = web_search.execute(query="test query")
    assert "placeholder" in result.lower() or "not implemented" in result.lower()
