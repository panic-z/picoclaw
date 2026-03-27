# picoclaw/cli/main.py
import sys
import os
import asyncio
import signal
import logging
from pathlib import Path
from threading import Thread, Event
from logging.handlers import RotatingFileHandler
from rich.console import Console

from picoclaw.core import Config
from picoclaw.tools import discover_tools, get_all_tools
from picoclaw.sessions import SessionStore, TokenCounter, ContextGuard, CommandHandler
from picoclaw.channels import CLIChannel, FeishuChannel
from picoclaw.routing import BindingTable, Router, load_bindings_from_yaml, Binding
from picoclaw.agents import AgentManager
from picoclaw.gateway import Gateway, GatewayServer
from picoclaw.bootstrap import BootstrapLoader
from picoclaw.memory import MemoryStore
from picoclaw.skills import SkillsManager
from picoclaw.core import PromptBuilder
from picoclaw.scheduling import HeartbeatService, CronService
from picoclaw.delivery import DeliveryQueue, DeliveryRunner
from picoclaw.concurrency import CommandQueue
from picoclaw.spawning import SpawnManager, Announcer
from picoclaw.concurrency.queue import LANE_SUBAGENT, LANE_ANNOUNCE, LANE_MEMORY
from picoclaw.memory.extractor import MemoryExtractor, MemoryProviderAdapter
from picoclaw.events import EventBus
from picoclaw.proactive.orders import StandingOrderManager
from picoclaw.webhooks.server import WebhookServer
from picoclaw.monitors.runner import MonitorRunner
from picoclaw.monitors.config import MonitorConfig, build_monitors_from_config
from picoclaw.adaptive import PatternTracker, SentimentSignal, NotificationBudget, BudgetConfig, AdaptiveToneEngine
from picoclaw.memory.consolidation import MemoryConsolidator
from picoclaw.channels.registry import ChannelRegistry
from picoclaw.delivery.rules import RoutingRuleEngine
from picoclaw.delivery.router import DeliveryRouter


def parse_active_hours(s: str) -> tuple[int, int]:
    """Parse active hours string like '8-22' into tuple."""
    try:
        parts = s.split("-")
        if len(parts) != 2:
            raise ValueError(f"Invalid format: {s}")
        return (int(parts[0]), int(parts[1]))
    except (ValueError, IndexError) as e:
        logging.warning(f"Invalid active hours format '{s}', using default 8-22: {e}")
        return (8, 22)


def setup_logging(log_dir: Path, log_level: str = "INFO") -> None:
    """Configure logging to both file and console."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "picoclaw.log"
    
    # Convert log level string to logging constant
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)
    
    # Get root logger and clear any existing handlers (prevent duplicates)
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # File handler with rotation (10MB max, keep 5 backups)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(detailed_formatter)
    
    # Console handler (only warnings and above to avoid cluttering)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    console_handler.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    
    # Add handlers
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    
    # Log startup
    logging.info("="*60)
    logging.info("PicoClaw started")
    logging.info(f"Log level: {log_level.upper()}")
    logging.info(f"Log file: {log_file}")
    logging.info("="*60)


def main() -> int:
    console = Console()
    config = Config.load()
    
    # Setup logging
    log_dir = Path(config.bootstrap_dir) / "logs"
    log_level = os.getenv("PICOCLAW_LOG_LEVEL", "INFO")
    setup_logging(log_dir, log_level)

    # Initialize sessions
    sessions_dir = Path(config.sessions_dir or ".picoclaw/sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    store = SessionStore(sessions_dir)

    # Initialize spawn manager
    spawn_manager = SpawnManager(
        max_per_parent=config.spawn_max_per_parent,
        max_global=config.spawn_max_global,
        max_depth=config.spawn_max_depth,
    )

    token_counter = TokenCounter(config.provider, config.model)
    guard = ContextGuard(token_counter, None)

    # Load bindings
    bindings_path = Path(config.bindings_file)
    if bindings_path.exists():
        binding_table = load_bindings_from_yaml(bindings_path)
    else:
        binding_table = BindingTable()
        binding_table.add(Binding("default", tier=5, match_key="default", match_value="*"))

    # Register tools — deferred to after services are wired (see below)

    # Initialize intelligence components
    bootstrap_dir = Path(config.bootstrap_dir)
    bootstrap_loader = BootstrapLoader(
        base_dir=bootstrap_dir,
        per_file_cap=config.per_file_token_cap,
        total_cap=config.total_token_cap,
    )
    bootstrap_loader.load()

    memory_store = MemoryStore(base_dir=Path(config.memory_dir))

    event_bus = EventBus()

    standing_order_mgr = StandingOrderManager(bootstrap_dir / "STANDING_ORDERS.md")
    standing_order_mgr.load()

    skills_manager = SkillsManager(
        skill_dirs=[Path(d) for d in config.skills_dirs],
        base_dir=bootstrap_dir,
    )
    skills_manager.discover()

    # Adaptive intelligence components
    picoclaw_dir = Path(config.memory_dir)
    pattern_tracker = PatternTracker(picoclaw_dir)
    sentiment = SentimentSignal()
    notification_budget = NotificationBudget(BudgetConfig(
        daily_budget=getattr(config, "proactive_daily_budget", 10),
        cooldown_seconds=getattr(config, "proactive_cooldown_seconds", 1800),
    ))
    tone_engine = AdaptiveToneEngine(pattern_tracker, notification_budget)
    memory_consolidator = MemoryConsolidator(memory_store)

    # Phase 4: Channel Registry, Routing Rules, Delivery Router
    channel_registry = ChannelRegistry(base_dir=bootstrap_dir)

    routing_rules_path = bootstrap_dir / "routing_rules.yaml"
    rule_engine = RoutingRuleEngine(routing_rules_path)

    _telegram_chat_id = getattr(config, "telegram_default_chat_id", None)
    _feishu_user_id = getattr(config, "feishu_default_user_id", None)
    default_peer_ids: dict[str, str] = {}
    if _telegram_chat_id:
        default_peer_ids["telegram"] = _telegram_chat_id
    if _feishu_user_id:
        default_peer_ids["feishu"] = _feishu_user_id

    delivery_router = DeliveryRouter(
        channel_registry=channel_registry,
        rule_engine=rule_engine,
        pattern_tracker=pattern_tracker,
        default_peer_ids=default_peer_ids,
    )

    prompt_builder = PromptBuilder(
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        skills_manager=skills_manager,
        memory_top_k=config.memory_top_k,
        memory_decay_rate=config.memory_decay_rate,
        tone_engine=tone_engine,
    )

    # Load agents (after prompt_builder is ready)
    agent_manager = AgentManager(config, prompt_builder=prompt_builder)
    agents_path = Path(config.agents_file)
    if agents_path.exists():
        agent_manager.load_from_yaml(agents_path)

    # Create resilience runner for default agent
    default_agent = agent_manager.get_config("default")
    resilience_runner = agent_manager.create_resilience_runner(default_agent) if default_agent else None

    # Create router (command_handler_factory will be set after all dependencies are ready)
    # Note: tools and router are wired after services — see below after cron_service creation.

    # Create gateway (central hub) with command queue
    command_queue = CommandQueue()
    gateway = Gateway(None, command_queue)
    gateway.set_output_channel(config.output_channel)

    # Initialize delivery system
    delivery_queue = DeliveryQueue(Path(".picoclaw/delivery"))
    delivery_runner = DeliveryRunner(delivery_queue, gateway)
    gateway.set_delivery_queue(delivery_queue)

    heartbeat_service = HeartbeatService(
        command_queue=command_queue,
        gateway=gateway,
        config=config,
        bootstrap_loader=bootstrap_loader,
        memory_store=memory_store,
        base_dir=Path(config.bootstrap_dir),
        interval=config.heartbeat_interval,
        active_hours=parse_active_hours(config.heartbeat_active_hours),
        delivery_queue=delivery_queue,
        event_bus=event_bus,
        standing_order_mgr=standing_order_mgr,
        delivery_router=delivery_router,
    )

    def _on_standing_order_event(order, event):
        logging.info("Standing order '%s' triggered by event %s", order.name, event.type)
        if order.escalation == "immediate":
            heartbeat_service.trigger()

    standing_order_mgr.wire_event_orders(event_bus, callback=_on_standing_order_event)

    monitor_config = MonitorConfig(bootstrap_dir / "monitors.yaml")
    monitor_config.load()
    monitor_runner = MonitorRunner(event_bus=event_bus)
    for monitor in build_monitors_from_config(monitor_config):
        monitor_runner.register(monitor)

    cron_service = CronService(
        command_queue=command_queue,
        gateway=gateway,
        config=config,
        cron_path=Path(config.cron_file),
        delivery_queue=delivery_queue,
    )

    # Wire scheduling tool with live services, then discover all tools
    from picoclaw.tools.builtin.scheduling import init_scheduling
    init_scheduling(heartbeat_service, cron_service, config)
    from picoclaw.tools.builtin.workspace import init_workspace
    init_workspace(
        bootstrap_loader=bootstrap_loader,
        skills_manager=skills_manager,
        heartbeat_service=heartbeat_service,
        bootstrap_dir=bootstrap_dir,
        global_skills_dir=Path(config.skills_dirs[0]),
    )
    discover_tools(plugins_dir=config.plugins_dir)
    tools = get_all_tools()

    # Register sessions_spawn tool (class-based, not discovered by decorator system)
    from picoclaw.tools.builtin.spawning import SessionsSpawnTool
    from picoclaw.tools import registry
    spawn_tool = SessionsSpawnTool(
        spawn_manager=spawn_manager,
        agent_manager=agent_manager,
        command_queue=command_queue,
        sessions_dir=str(sessions_dir),
        parent_tools={},  # populated after registration below
    )
    registry.register(spawn_tool)
    tools = get_all_tools()  # refresh to include spawn tool
    # Now populate parent_tools with the complete tool set (including sessions_spawn)
    spawn_tool._parent_tools = {t.name: t for t in tools}

    # Create router now that tools are ready
    router = Router(
        binding_table=binding_table,
        agent_manager=agent_manager,
        store=store,
        tools=tools,
        command_handler_factory=None,  # Set below after all dependencies
        command_queue=command_queue,
    )
    gateway._router = router

    # Wire adaptive pattern tracking
    router.set_pattern_tracker(pattern_tracker, sentiment)

    # Wire announcer for spawn result delivery
    announcer = Announcer(gateway)
    spawn_manager.set_announcer(announcer)

    # Set subagent and announce lane concurrency
    command_queue.set_concurrency(LANE_SUBAGENT, config.spawn_max_global)
    command_queue.set_concurrency(LANE_ANNOUNCE, config.spawn_max_global)
    command_queue.set_concurrency(LANE_MEMORY, 1)

    # Ensure the shared thread pool is large enough for all concurrent work:
    # MAIN(1) + CRON(1) + HEARTBEAT(1) + MEMORY(1) + SUBAGENT + ANNOUNCE + buffer(8)
    from picoclaw.concurrency.lane import LaneQueue
    total_workers = 1 + 1 + 1 + 1 + config.spawn_max_global + config.spawn_max_global + 8
    LaneQueue.resize_shared_executor(max(32, total_workers))

    # Wire auto memory extractor
    if config.memory_auto_extract:
        _extract_api_key = config.openai_api_key if config.provider == "openai" else config.anthropic_api_key
        if not _extract_api_key:
            logging.warning(
                "memory_auto_extract=True but no API key configured for provider '%s'; "
                "auto memory extraction disabled. Set ANTHROPIC_API_KEY or OPENAI_API_KEY.",
                config.provider,
            )
        else:
            from picoclaw.providers import AnthropicProvider, OpenAIProvider

            if config.provider == "openai":
                base_provider = OpenAIProvider(
                    api_key=_extract_api_key,
                    model=config.memory_extract_model or config.model,
                )
            else:
                base_provider = AnthropicProvider(
                    api_key=_extract_api_key,
                    model=config.memory_extract_model or config.model,
                )
            extraction_provider = MemoryProviderAdapter(base_provider)
            memory_extractor = MemoryExtractor(
                provider=extraction_provider,
                memory_store=memory_store,
                dedup_threshold=config.memory_dedup_threshold,
            )
            router.set_memory_extractor(memory_extractor)

    # Command handler factory (set after all dependencies are ready)
    def command_handler_factory(messages, agent_id="default"):
        return CommandHandler(
            store, guard, messages, router=router,
            memory_store=memory_store, prompt_builder=prompt_builder,
            skills_manager=skills_manager, current_agent_id=agent_id,
            heartbeat_service=heartbeat_service,
            cron_service=cron_service,
            command_queue=command_queue,
            delivery_queue=delivery_queue,
            delivery_runner=delivery_runner,
            resilience_runner=resilience_runner,
        )

    router._command_handler_factory = command_handler_factory

    # Setup and register channels
    if "cli" in config.enabled_channels:
        cli_channel = CLIChannel(console)
        cli_channel.set_gateway(gateway)
        gateway.register_channel(cli_channel)

    if "feishu" in config.enabled_channels:
        if not config.feishu_app_id or not config.feishu_app_secret:
            console.print("[red]Error: FEISHU_APP_ID and FEISHU_APP_SECRET required[/red]")
            return 1
        feishu_channel = FeishuChannel(
            app_id=config.feishu_app_id,
            app_secret=config.feishu_app_secret,
            webhook_port=config.feishu_webhook_port,
        )
        feishu_channel.set_gateway(gateway)
        gateway.register_channel(feishu_channel)

    if "telegram" in config.enabled_channels:
        telegram_token = getattr(config, "telegram_bot_token", None) or os.getenv("TELEGRAM_BOT_TOKEN")
        if not telegram_token:
            console.print("[red]Error: TELEGRAM_BOT_TOKEN required for telegram channel[/red]")
            return 1
        from picoclaw.channels.telegram import TelegramChannel
        telegram_channel = TelegramChannel(
            bot_token=telegram_token,
            default_chat_id=getattr(config, "telegram_default_chat_id", None),
        )
        telegram_channel.set_gateway(gateway)
        gateway.register_channel(telegram_channel)

    if "discord" in config.enabled_channels:
        discord_token = getattr(config, "discord_bot_token", None) or os.getenv("DISCORD_BOT_TOKEN")
        if not discord_token:
            console.print("[red]Error: DISCORD_BOT_TOKEN required for discord channel[/red]")
            return 1
        from picoclaw.channels.discord import DiscordChannel
        discord_channel = DiscordChannel(
            bot_token=discord_token,
            default_channel_id=getattr(config, "discord_default_channel_id", None),
        )
        discord_channel.set_gateway(gateway)
        gateway.register_channel(discord_channel)

    # Start WebSocket server if enabled
    ws_server = None
    if config.gateway_enabled:
        ws_server = GatewayServer(gateway, port=config.gateway_port)

        def run_ws_server():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(ws_server.start())
            loop.run_forever()

        ws_thread = Thread(target=run_ws_server, daemon=True)
        ws_thread.start()
        console.print(f"[dim]WebSocket: ws://localhost:{config.gateway_port}[/dim]")

    webhook_secret = getattr(config, "webhook_secret", None)
    webhook_port = getattr(config, "webhook_port", 18790)
    webhook_server = WebhookServer(
        event_bus=event_bus,
        gateway=gateway,
        secret=webhook_secret,
        host="127.0.0.1",
        port=webhook_port,
    )

    console.print(f"[bold]PicoClaw v0.1.0[/bold] | {config.provider} ({config.model})")
    console.print(f"Channels: {', '.join(config.enabled_channels)} | Heartbeat: {config.heartbeat_interval}s | Type /help for commands\n")

    # Start delivery runner
    delivery_runner.start()

    # Start all registered channels
    for channel in [gateway.get_channel(name) for name in config.enabled_channels]:
        if channel:
            channel.start()
            channel_registry.mark_available(channel.name, True)

    # Start scheduling services
    heartbeat_service.start()
    # Register daily memory consolidation at 23:55
    cron_service.register_callback_job(
        name="memory_consolidation_daily",
        schedule="55 23 * * *",
        callback=lambda: memory_consolidator.run_daily(),
    )
    # Register weekly memory consolidation on Sundays at 23:50
    cron_service.register_callback_job(
        name="memory_consolidation_weekly",
        schedule="50 23 * * 0",
        callback=lambda: memory_consolidator.run_weekly(),
    )
    cron_service.start()
    monitor_runner.start()
    webhook_server.start()

    # Wait for shutdown
    shutdown_event = Event()

    def handle_shutdown(signum, frame):
        shutdown_event.set()

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    try:
        shutdown_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        console.print("\n[dim]Bye![/dim]")
        logging.info("Shutting down PicoClaw...")
        delivery_runner.stop()
        heartbeat_service.stop()
        cron_service.stop()
        monitor_runner.stop()
        webhook_server.stop()
        pattern_tracker.save()
        for channel in [gateway.get_channel(name) for name in config.enabled_channels]:
            if channel:
                channel_registry.mark_available(channel.name, False)
                channel.stop()
        logging.info("PicoClaw shutdown complete")
        logging.shutdown()

    return 0


if __name__ == "__main__":
    sys.exit(main())
