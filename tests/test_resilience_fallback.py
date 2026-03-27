# tests/test_resilience_fallback.py
from picoclaw.resilience import get_fallback_chain

def test_fallback_gpt4o():
    chain = get_fallback_chain("gpt-4o")
    assert "gpt-4o-mini" in chain

def test_fallback_sonnet():
    chain = get_fallback_chain("claude-sonnet-4-20250514")
    assert len(chain) > 0

def test_fallback_unknown_model():
    chain = get_fallback_chain("unknown-model")
    assert chain == []
