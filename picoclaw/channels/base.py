from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Media:
    type: str
    url: str
    name: str = ""
    mime_type: str = ""


@dataclass
class InboundMessage:
    text: str
    sender_id: str
    channel: str = ""
    account_id: str = ""
    peer_id: str = ""
    is_group: bool = False
    media: list[Media] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    target_session_key: str | None = None


class Channel(ABC):
    name: str = "unknown"
    max_message_length: int = 0  # 0 = unlimited

    @abstractmethod
    def receive(self) -> InboundMessage | None:
        """Block until message arrives. Return None to signal shutdown."""

    @abstractmethod
    def send(self, to: str, text: str, **kwargs) -> bool:
        """Send response to peer_id. Returns success."""

    def start(self) -> None:
        """Called when channel starts."""
        pass

    def stop(self) -> None:
        """Called on shutdown."""
        pass
