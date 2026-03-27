from dataclasses import dataclass


@dataclass
class AgentConfig:
    id: str
    name: str
    personality: str = ""
    provider: str = ""
    model: str = ""
    dm_scope: str = "per-peer"
    tools: list[str] | None = None

    def system_prompt(self) -> str:
        parts = [f"You are {self.name}."]
        if self.personality:
            parts.append(self.personality)
        return " ".join(parts)
