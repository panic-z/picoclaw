def build_session_key(
    agent_id: str,
    channel: str,
    account_id: str,
    peer_id: str,
    dm_scope: str = "per-peer",
) -> str:
    """Build session key based on dm_scope.

    Args:
        agent_id: The agent identifier
        channel: The channel/platform (e.g., "cli", "feishu")
        account_id: The bot account identifier
        peer_id: The user/peer identifier
        dm_scope: Session isolation strategy:
            - "main": Shared session for all users of an agent
            - "per-peer": Each user gets isolated session (default)
            - "per-channel-peer": Per platform per user isolation
            - "per-account-channel-peer": Most isolated (per bot account, per platform, per user)

    Returns:
        A session key string based on the dm_scope
    """
    if dm_scope == "main":
        return f"agent:{agent_id}:main"
    if dm_scope == "per-peer":
        return f"agent:{agent_id}:direct:{peer_id}"
    if dm_scope == "per-channel-peer":
        return f"agent:{agent_id}:{channel}:direct:{peer_id}"
    if dm_scope == "per-account-channel-peer":
        return f"agent:{agent_id}:{channel}:{account_id}:direct:{peer_id}"
    return f"agent:{agent_id}:direct:{peer_id}"


def parse_agent_id(session_key: str) -> str:
    """Extract agent_id from a session key.

    Session keys follow the format 'agent:{agent_id}:...'.
    Returns 'default' if the format is unexpected.
    """
    parts = session_key.split(":")
    if len(parts) >= 2 and parts[0] == "agent":
        return parts[1]
    return "default"
