import threading
from copy import copy
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from picoclaw.agents.config import AgentConfig
from picoclaw.resilience import AuthProfile, ProfileManager, ResilienceRunner, get_fallback_chain

if TYPE_CHECKING:
    from picoclaw.core.config import Config
    from picoclaw.core.loop import AgentLoop
    from picoclaw.core.prompt_builder import PromptBuilder
    from picoclaw.providers.base import LLMProvider
    from picoclaw.tools.base import Tool


class AgentManager:
    def __init__(
        self,
        global_config: "Config",
        prompt_builder: "PromptBuilder | None" = None,
    ):
        self._global_config = global_config
        self._prompt_builder = prompt_builder
        self._lock = threading.Lock()
        self._agents: dict[str, AgentConfig] = {}
        self._providers: dict[str, "LLMProvider"] = {}
        self._profile_manager: ProfileManager | None = None
        self._ensure_default_agent()

    def _ensure_default_agent(self) -> None:
        if "default" not in self._agents:
            self._agents["default"] = AgentConfig(
                id="default",
                name="Assistant",
                personality=self._global_config.system_prompt,
            )

    def add_agent(self, config: AgentConfig) -> None:
        with self._lock:
            self._agents[config.id] = config

    def get_config(self, agent_id: str) -> AgentConfig | None:
        with self._lock:
            return self._agents.get(agent_id)

    def list_agents(self) -> list[AgentConfig]:
        with self._lock:
            return list(self._agents.values())

    def load_from_yaml(self, path: Path) -> None:
        if not path.exists():
            return
        
        with open(path) as f:
            data = yaml.safe_load(f)
        
        with self._lock:
            for agent_data in data.get("agents", []):
                config = AgentConfig(
                    id=agent_data["id"],
                    name=agent_data["name"],
                    personality=agent_data.get("personality", ""),
                    provider=agent_data.get("provider", ""),
                    model=agent_data.get("model", ""),
                    dm_scope=agent_data.get("dm_scope", "per-peer"),
                    tools=agent_data.get("tools"),
                )
                self._agents[config.id] = config

    def create_agent_loop(
        self,
        agent_id: str,
        tools: list["Tool"],
        channel: str = "cli",
    ) -> "AgentLoop":
        """Create an AgentLoop for the specified agent with tools."""
        from picoclaw.core.loop import AgentLoop

        agent_config = self.get_config(agent_id)
        if not agent_config:
            agent_config = self.get_config("default")
        if not agent_config:
            raise ValueError(f"Agent not found: {agent_id}")

        provider = self._get_or_create_provider(agent_config)

        loop_config = copy(self._global_config)
        loop_config.system_prompt = agent_config.system_prompt()

        loop = AgentLoop(
            config=loop_config,
            provider=provider,
            prompt_builder=self._prompt_builder,
            agent_id=agent_id,
            channel=channel,
        )
        for tool in tools:
            loop.register_tool(tool)

        return loop

    def _get_or_create_provider(self, config: AgentConfig) -> "LLMProvider":
        """Get cached provider or create new one."""
        from picoclaw.providers import AnthropicProvider, OpenAIProvider

        provider_name = config.provider or self._global_config.provider
        model = config.model or self._global_config.model
        cache_key = f"{provider_name}:{model}"

        with self._lock:
            if cache_key not in self._providers:
                if provider_name == "openai":
                    api_key = self._global_config.openai_api_key or ""
                    self._providers[cache_key] = OpenAIProvider(api_key=api_key, model=model)
                else:
                    api_key = self._global_config.anthropic_api_key or ""
                    self._providers[cache_key] = AnthropicProvider(api_key=api_key, model=model)

            return self._providers[cache_key]

    def _get_or_create_profile_manager(self) -> ProfileManager:
        with self._lock:
            if self._profile_manager is None:
                profiles = []
                if self._global_config.openai_api_key:
                    profiles.append(AuthProfile(api_key=self._global_config.openai_api_key, provider="openai"))
                if self._global_config.anthropic_api_key:
                    profiles.append(AuthProfile(api_key=self._global_config.anthropic_api_key, provider="anthropic"))
                self._profile_manager = ProfileManager(profiles)
            return self._profile_manager

    def create_resilience_runner(self, agent_config: AgentConfig) -> ResilienceRunner:
        provider_name = agent_config.provider or self._global_config.provider
        model = agent_config.model or self._global_config.model

        def provider_factory(api_key: str, model_id: str) -> "LLMProvider":
            from picoclaw.providers import AnthropicProvider, OpenAIProvider

            if provider_name == "openai":
                return OpenAIProvider(api_key=api_key, model=model_id)
            return AnthropicProvider(api_key=api_key, model=model_id)

        return ResilienceRunner(
            profile_manager=self._get_or_create_profile_manager(),
            provider_factory=provider_factory,
            model_id=model,
            fallback_models=get_fallback_chain(model),
        )
