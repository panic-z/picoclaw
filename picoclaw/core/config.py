from dataclasses import dataclass, field
from enum import Enum
import os
import logging

from dotenv import load_dotenv


class SafetyMode(Enum):
    YOLO = "yolo"
    NORMAL = "normal"
    PARANOID = "paranoid"


@dataclass
class Config:
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    system_prompt: str = "You are a helpful assistant with access to shell commands."
    safety_mode: SafetyMode = SafetyMode.NORMAL
    max_iterations: int = 20
    shell_timeout: int = 60
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    plugins_dir: str | None = None
    sessions_dir: str | None = None
    # Feishu
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_webhook_port: int = 8080
    feishu_verification_token: str | None = None
    # Channels
    enabled_channels: list[str] = field(default_factory=lambda: ["cli"])
    # Gateway
    gateway_enabled: bool = False
    gateway_port: int = 8765
    # Routing
    agents_file: str = ".picoclaw/agents.yaml"
    bindings_file: str = ".picoclaw/bindings.yaml"
    # Scheduling
    heartbeat_interval: int = 60
    heartbeat_active_hours: str = "8-22"
    cron_file: str = ".picoclaw/cron.yaml"
    output_channel: str = "cli"
    # Intelligence / prompt builder
    bootstrap_dir: str = ".picoclaw"
    memory_dir: str = ".picoclaw"
    skills_dirs: list[str] = field(default_factory=lambda: [".picoclaw/skills"])
    memory_top_k: int = 3
    memory_decay_rate: float = 0.01
    per_file_token_cap: int = 20000
    total_token_cap: int = 150000
    # Spawning
    spawn_max_per_parent: int = 5
    spawn_max_global: int = 8
    spawn_max_depth: int = 2
    # Auto memory extraction
    memory_auto_extract: bool = True
    memory_extract_model: str | None = None
    memory_dedup_threshold: float = 0.85

    @classmethod
    def load(cls) -> "Config":
        # Load .env file (searches current dir and parents)
        load_dotenv()
        
        config = cls()
        config._load_from_env()
        return config

    def _load_from_env(self) -> None:
        if key := os.getenv("ANTHROPIC_API_KEY"):
            self.anthropic_api_key = key
        if key := os.getenv("OPENAI_API_KEY"):
            self.openai_api_key = key
        if provider := os.getenv("PICOCLAW_PROVIDER"):
            self.provider = provider
        if model := os.getenv("PICOCLAW_MODEL"):
            self.model = model
        if safety := os.getenv("PICOCLAW_SAFETY_MODE"):
            try:
                self.safety_mode = SafetyMode(safety)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SAFETY_MODE '{safety}', using default: {self.safety_mode.value}")
        if plugins := os.getenv("PICOCLAW_PLUGINS_DIR"):
            self.plugins_dir = plugins
        if sessions := os.getenv("PICOCLAW_SESSIONS_DIR"):
            self.sessions_dir = sessions
        if app_id := os.getenv("FEISHU_APP_ID"):
            self.feishu_app_id = app_id
        if app_secret := os.getenv("FEISHU_APP_SECRET"):
            self.feishu_app_secret = app_secret
        if port := os.getenv("FEISHU_WEBHOOK_PORT"):
            try:
                self.feishu_webhook_port = int(port)
            except ValueError:
                logging.warning(f"Invalid FEISHU_WEBHOOK_PORT '{port}', using default: {self.feishu_webhook_port}")
        if token := os.getenv("FEISHU_VERIFICATION_TOKEN"):
            self.feishu_verification_token = token
        if channels := os.getenv("PICOCLAW_CHANNELS"):
            self.enabled_channels = [c.strip() for c in channels.split(",")]
        if gateway := os.getenv("PICOCLAW_GATEWAY_ENABLED"):
            self.gateway_enabled = gateway.lower() in ("true", "1", "yes")
        if port := os.getenv("PICOCLAW_GATEWAY_PORT"):
            try:
                self.gateway_port = int(port)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_GATEWAY_PORT '{port}', using default: {self.gateway_port}")
        if agents := os.getenv("PICOCLAW_AGENTS_FILE"):
            self.agents_file = agents
        if bindings := os.getenv("PICOCLAW_BINDINGS_FILE"):
            self.bindings_file = bindings
        if val := os.getenv("PICOCLAW_HEARTBEAT_INTERVAL"):
            try:
                self.heartbeat_interval = max(10, int(val))
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_HEARTBEAT_INTERVAL '{val}', using default: {self.heartbeat_interval}")
        if val := os.getenv("PICOCLAW_HEARTBEAT_ACTIVE_HOURS"):
            self.heartbeat_active_hours = val
            parts = self.heartbeat_active_hours.split("-")
            try:
                start, end = int(parts[0]), int(parts[1])
                if not (0 <= start <= 23 and 0 <= end <= 23):
                    raise ValueError()
            except (ValueError, IndexError):
                logging.warning("Invalid PICOCLAW_HEARTBEAT_ACTIVE_HOURS '%s', using default '8-22'", val)
                self.heartbeat_active_hours = "8-22"
        if val := os.getenv("PICOCLAW_CRON_FILE"):
            self.cron_file = val
        if val := os.getenv("PICOCLAW_OUTPUT_CHANNEL"):
            self.output_channel = val
        if bootstrap_dir := os.getenv("PICOCLAW_BOOTSTRAP_DIR"):
            self.bootstrap_dir = bootstrap_dir
        if memory_dir := os.getenv("PICOCLAW_MEMORY_DIR"):
            self.memory_dir = memory_dir
        if skills_dirs := os.getenv("PICOCLAW_SKILLS_DIRS"):
            self.skills_dirs = [d.strip() for d in skills_dirs.split(",")]
        if top_k := os.getenv("PICOCLAW_MEMORY_TOP_K"):
            try:
                self.memory_top_k = max(1, int(top_k))
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_MEMORY_TOP_K '{top_k}', using default: {self.memory_top_k}")
        if decay := os.getenv("PICOCLAW_MEMORY_DECAY_RATE"):
            try:
                rate = float(decay)
                if not (0.0 <= rate <= 1.0):
                    logging.warning("PICOCLAW_MEMORY_DECAY_RATE must be in [0,1], got %s, using default", rate)
                else:
                    self.memory_decay_rate = rate
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_MEMORY_DECAY_RATE '{decay}', using default: {self.memory_decay_rate}")
        if per_file := os.getenv("PICOCLAW_PER_FILE_TOKEN_CAP"):
            try:
                self.per_file_token_cap = int(per_file)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_PER_FILE_TOKEN_CAP '{per_file}', using default: {self.per_file_token_cap}")
        if total := os.getenv("PICOCLAW_TOTAL_TOKEN_CAP"):
            try:
                self.total_token_cap = int(total)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_TOTAL_TOKEN_CAP '{total}', using default: {self.total_token_cap}")
        if val := os.getenv("PICOCLAW_SPAWN_MAX_PER_PARENT"):
            try:
                self.spawn_max_per_parent = int(val)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_PER_PARENT '{val}', using default: {self.spawn_max_per_parent}")
        if val := os.getenv("PICOCLAW_SPAWN_MAX_GLOBAL"):
            try:
                self.spawn_max_global = int(val)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_GLOBAL '{val}', using default: {self.spawn_max_global}")
        if val := os.getenv("PICOCLAW_SPAWN_MAX_DEPTH"):
            try:
                depth = int(val)
                self.spawn_max_depth = min(depth, 5)
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_SPAWN_MAX_DEPTH '{val}', using default: {self.spawn_max_depth}")
        if val := os.getenv("PICOCLAW_MEMORY_AUTO_EXTRACT"):
            self.memory_auto_extract = val.lower() not in ("false", "0", "no")
        if val := os.getenv("PICOCLAW_MEMORY_EXTRACT_MODEL"):
            self.memory_extract_model = val
        if val := os.getenv("PICOCLAW_MEMORY_DEDUP_THRESHOLD"):
            try:
                thresh = float(val)
                if not (0.0 < thresh <= 1.0):
                    logging.warning("PICOCLAW_MEMORY_DEDUP_THRESHOLD must be in (0,1], got %s, using default", thresh)
                else:
                    self.memory_dedup_threshold = thresh
            except ValueError:
                logging.warning(f"Invalid PICOCLAW_MEMORY_DEDUP_THRESHOLD '{val}', using default: {self.memory_dedup_threshold}")
