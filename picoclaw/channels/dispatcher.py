# picoclaw/channels/dispatcher.py
from typing import Callable

from picoclaw.channels.base import InboundMessage
from picoclaw.channels.manager import ChannelManager
from picoclaw.core.loop import AgentLoop
from picoclaw.core.message import Message
from picoclaw.sessions import SessionStore, CommandHandler


def build_session_key(channel: str, account_id: str, peer_id: str) -> str:
    """Build unique session key for peer-scoped sessions."""
    return f"{channel}:{account_id}:{peer_id}"


def run_agent_turn(
    inbound: InboundMessage,
    manager: ChannelManager,
    store: SessionStore,
    agent_factory: Callable[[], AgentLoop],
    command_handler_factory: Callable[[list[Message]], CommandHandler],
) -> None:
    """Process one inbound message through the agent."""

    # 1. Get or create session for this peer
    session_key = build_session_key(
        inbound.channel, inbound.account_id, inbound.peer_id
    )
    session_id = store.get_or_create_session(session_key)

    # 2. Load session messages
    messages = store.load_session(session_id)

    # 3. Check for commands first
    commands = command_handler_factory(messages)
    result = commands.parse(inbound.text)
    if result.handled:
        if result.output:
            channel = manager.get(inbound.channel)
            if channel:
                channel.send(inbound.peer_id, result.output)
        return

    # 4. Run agent
    agent = agent_factory()
    agent.messages = messages
    response = agent.run(inbound.text)

    # 5. Save and respond
    store.save_turn(agent.messages)

    channel = manager.get(inbound.channel)
    if channel:
        channel.send(inbound.peer_id, response)
