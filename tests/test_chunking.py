# tests/test_chunking.py
from picoclaw.delivery import chunk_message


def test_chunk_short_message():
    result = chunk_message("Hello", 100)
    assert result == ["Hello"]


def test_chunk_unlimited():
    result = chunk_message("Hello" * 1000, 0)
    assert result == ["Hello" * 1000]


def test_chunk_empty_string():
    result = chunk_message("", 100)
    assert result == [""]


def test_chunk_at_paragraph():
    text = "Para one.\n\nPara two.\n\nPara three."
    result = chunk_message(text, 20)
    assert len(result) >= 2
    assert "Para one." in result[0]


def test_chunk_preserves_code_fence():
    text = "Before\n\n```python\ncode here\n```\n\nAfter"
    result = chunk_message(text, 25)
    for chunk in result:
        if "```" in chunk:
            assert chunk.count("```") % 2 == 0, f"Unbalanced fences in chunk: {chunk!r}"


def test_chunk_at_line_break():
    text = "Line one\nLine two\nLine three\nLine four"
    result = chunk_message(text, 20)
    assert len(result) >= 2
    for chunk in result:
        assert not chunk.startswith("\n")
        assert not chunk.endswith("\n")


def test_chunk_hard_cut_fallback():
    text = "abcdefghijklmnopqrstuvwxyz"
    result = chunk_message(text, 10)
    assert result == ["abcdefghij", "klmnopqrst", "uvwxyz"]
