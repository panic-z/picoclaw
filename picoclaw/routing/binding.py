from dataclasses import dataclass


@dataclass
class Binding:
    agent_id: str
    tier: int
    match_key: str
    match_value: str
    priority: int = 0


class BindingTable:
    def __init__(self):
        self._bindings: list[Binding] = []

    def add(self, binding: Binding) -> None:
        self._bindings.append(binding)
        self._bindings.sort(key=lambda b: (b.tier, -b.priority))

    def resolve(
        self, channel: str, account_id: str, guild_id: str, peer_id: str
    ) -> tuple[str | None, Binding | None]:
        for b in self._bindings:
            if self._matches(b, channel, account_id, guild_id, peer_id):
                return b.agent_id, b
        return None, None

    def _matches(
        self, b: Binding, channel: str, account_id: str, guild_id: str, peer_id: str
    ) -> bool:
        if b.tier == 1 and b.match_key == "peer_id":
            if ":" in b.match_value:
                return b.match_value == f"{channel}:{peer_id}"
            return b.match_value == peer_id
        if b.tier == 2 and b.match_key == "guild_id":
            return b.match_value == guild_id
        if b.tier == 3 and b.match_key == "account_id":
            return b.match_value == account_id
        if b.tier == 4 and b.match_key == "channel":
            return b.match_value == channel
        if b.tier == 5 and b.match_key == "default":
            return True
        return False

    def list_bindings(self) -> list[Binding]:
        return list(self._bindings)
