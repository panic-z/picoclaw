from typing import TYPE_CHECKING

from picoclaw.channels.base import InboundMessage
from picoclaw.spawning.manager import SpawnRecord

import logging

if TYPE_CHECKING:
    from picoclaw.gateway.server import Gateway

logger = logging.getLogger(__name__)


class Announcer:
    def __init__(self, gateway: "Gateway"):
        self._gateway = gateway

    def announce(self, record: SpawnRecord) -> None:
        text = (
            f"[Delegation result from {record.agent_id} "
            f"(run_id: {record.run_id})]\n"
            f"Task: {record.task}\n"
            f"Status: {record.status}\n\n"
            f"{record.result or '(no result)'}"
        )
        msg = InboundMessage(
            text=text,
            sender_id="system",
            channel="internal",
            account_id="system",
            peer_id=f"subagent:{record.run_id}",
            target_session_key=record.parent_session_key,
        )
        self._gateway.submit(msg).add_done_callback(
            lambda f: logger.error(
                "Failed to deliver announce for run_id=%s: %s",
                record.run_id, f.exception(),
            ) if not f.cancelled() and f.exception() else None
        )
