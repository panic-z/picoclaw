import pytest
from picoclaw.routing.session_key import build_session_key, parse_agent_id


def test_session_key_main():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local",
        peer_id="user1", dm_scope="main"
    )
    assert key == "agent:luna:main"


def test_session_key_per_peer():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local",
        peer_id="user1", dm_scope="per-peer"
    )
    assert key == "agent:luna:direct:user1"


def test_session_key_per_channel_peer():
    key = build_session_key(
        agent_id="sage", channel="feishu", account_id="bot-001",
        peer_id="user1", dm_scope="per-channel-peer"
    )
    assert key == "agent:sage:feishu:direct:user1"


def test_session_key_per_account_channel_peer():
    key = build_session_key(
        agent_id="sage", channel="feishu", account_id="bot-001",
        peer_id="user1", dm_scope="per-account-channel-peer"
    )
    assert key == "agent:sage:feishu:bot-001:direct:user1"


def test_session_key_default_scope():
    key = build_session_key(
        agent_id="luna", channel="cli", account_id="local", peer_id="user1"
    )
    assert key == "agent:luna:direct:user1"  # Default is per-peer


def test_parse_agent_id_simple():
    assert parse_agent_id("agent:luna:direct:user1") == "luna"


def test_parse_agent_id_with_subagent():
    assert parse_agent_id("agent:luna:direct:user1:subagent:abc123") == "luna"


def test_parse_agent_id_main_scope():
    assert parse_agent_id("agent:sage:main") == "sage"


def test_parse_agent_id_fallback():
    assert parse_agent_id("unexpected-format") == "default"
