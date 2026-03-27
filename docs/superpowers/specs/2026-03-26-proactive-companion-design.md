# Proactive Companion Stack — Design Spec

**Date**: 2026-03-26
**Status**: Approved
**Goal**: Transform picoclaw from a reactive assistant into a proactive, world-aware companion that actively initiates meaningful conversations with the user.

**Inspiration**: OpenClaw's proactive engagement architecture (heartbeat, standing orders, event-driven triggers, multi-channel announce delivery).

---

## Requirements Summary

| Requirement | Priority |
|---|---|
| Time-based check-ins | High |
| Event-driven nudges | High |
| Context-aware follow-ups | High |
| Mood/energy awareness | Medium |
| Adaptive tone | High |
| Multi-channel smart routing | High |
| Information feeds (RSS, crypto, weather) | Highest |
| System/device signals | High |
| Code/dev tool monitoring | High |
| Calendar awareness | Medium |
| Email/messaging monitoring | Medium |

**Deployment model**: Start local, evolve to cloud hybrid.
**Timing model**: Hybrid — user-defined rules as guardrails + learned patterns within those bounds.
**Personality model**: Adaptive — learns preferred tone from user interactions over time.

---

## Architecture Overview

Four phases, each independently useful, layered on top of picoclaw's existing architecture.

```
Phase 4: Multi-Channel Smart Routing
  DeliveryRouter, routing rules, Telegram/Discord adapters
       |
Phase 3: Adaptive Intelligence
  PatternTracker, layered memory, tone engine, fatigue prevention
       |
Phase 2: World Awareness
  MonitorRunner, feed monitors, system monitors, event classification
       |
Phase 1: Proactive Engine
  Standing orders, EventBus, enhanced heartbeat, webhook endpoints
       |
Existing Picoclaw
  HeartbeatService, CronService, MemoryStore, ChannelManager, Gateway
```

---

## Phase 1: Proactive Engine

The foundation — the "brain" that decides when and why to reach out.

### 1.1 Standing Orders (`STANDING_ORDERS.md`)

A new bootstrap file loaded alongside `SOUL.md` and `HEARTBEAT.md` every session. Defines the agent's autonomous authority using structured YAML.

**Structure:**

```yaml
orders:
  - name: morning-briefing
    scope: "Compile weather, calendar, and market summary"
    trigger: heartbeat
    approval: none
    escalation: never

  - name: urgent-pr-review
    scope: "Alert when assigned PR has CI failure"
    trigger: event(github.ci_failed)
    approval: none
    escalation: immediate

  - name: expense-report
    scope: "Draft weekly expense summary"
    trigger: cron(0 17 * * 5)
    approval: confirm
    escalation: never
```

**Approval levels:**

| Level | Behavior |
|---|---|
| `none` | Fully autonomous — agent acts and reports |
| `confirm` | Agent drafts action, asks user before executing |
| `escalate` | Agent flags to user immediately, waits for instructions |

**Escalation levels:**

| Level | Behavior |
|---|---|
| `never` | Only surfaces during normal heartbeat triage |
| `on_error` | Interrupts user if the autonomous action fails |
| `immediate` | Bypasses quiet hours and notification budgets |

**Implementation notes:**
- Parsed at bootstrap time by `PromptBuilder`, injected into system prompt.
- Standing orders with `trigger: heartbeat` are evaluated every heartbeat cycle.
- Standing orders with `trigger: event(...)` register as EventBus subscribers.
- Standing orders with `trigger: cron(...)` create corresponding CronService jobs.
- A new `StandingOrderManager` handles parsing, validation, and trigger wiring.

### 1.2 Event Bus

Lightweight in-process pub/sub system for decoupling event producers from consumers.

**Interface:**

```python
class EventBus:
    def publish(self, event: Event) -> None
    def subscribe(self, event_type: str, callback: Callable, immediate: bool = False) -> None
    def unsubscribe(self, event_type: str, callback: Callable) -> None
    def drain(self, max_age_seconds: int = 3600) -> list[Event]
```

**Event dataclass:**

```python
@dataclass
class Event:
    type: str           # e.g., "github.ci_failed", "market.price_alert"
    source: str         # monitor name or "webhook"
    payload: dict       # source-specific data
    timestamp: float    # unix timestamp
    priority: Priority  # CRITICAL, HIGH, NORMAL, LOW
```

**Two consumption modes:**
- **Immediate**: Callback fires on `publish()`. Used for `escalation: immediate` standing orders and `priority: CRITICAL` events.
- **Batched**: Events accumulate in an internal deque. The heartbeat calls `drain()` each cycle to collect pending events for triage.

**Implementation notes:**
- Thread-safe via `threading.Lock` on the event deque.
- Events older than `max_age_seconds` are discarded on drain.
- No persistence — events are ephemeral. If the process restarts, queued events are lost (acceptable for local-first deployment).

### 1.3 Enhanced Heartbeat

The existing `HeartbeatService` evolves from "run instructions periodically" to "triage engine."

**New heartbeat cycle:**

1. Wake up on interval (existing behavior).
2. Drain batched events from EventBus.
3. Load active standing orders from `StandingOrderManager`.
4. Evaluate which standing orders are triggered by current events + time.
5. Build a triage prompt containing: pending events, triggered standing orders, notification budget status, user receptivity score (Phase 3).
6. Execute agent turn with triage context via existing `AgentLoop`.
7. Agent decides what to surface, what to defer, what to discard.
8. Route output via `DeliveryQueue` (existing) or `DeliveryRouter` (Phase 4).

**Triage prompt template:**

```
## Heartbeat Triage
Time: {current_time}
Events since last heartbeat: {event_count}
{formatted_events}

Standing orders triggered: {triggered_orders}

Notification budget: {remaining}/{daily_max} messages remaining today
Last proactive message: {time_since_last}
User receptivity (current hour): {receptivity_score}

Decide: What should be surfaced to the user right now? What can wait?
If nothing warrants attention, respond with HEARTBEAT_OK.
```

**Key behavior**: If the agent responds with `HEARTBEAT_OK`, no message is delivered to the user. This prevents notification spam from uneventful heartbeats.

**Backward compatibility**: The existing `HEARTBEAT.md` free-text instructions are still loaded and appended to the triage prompt. Users who don't adopt standing orders keep their existing behavior.

### 1.4 Webhook Endpoints

Two new HTTP endpoints added to the existing gateway server (alongside the WebSocket endpoint).

**`POST /hooks/wake`**
- Pushes an event to the EventBus for processing at next heartbeat (or immediately if priority is critical/high).
- Body: `{ "type": "string", "payload": {}, "priority": "normal" }`
- Auth: Bearer token from config (`webhook_secret`).
- Use case: Gmail Pub/Sub push, GitHub webhook, IFTTT, Zapier, custom scripts.

**`POST /hooks/agent`**
- Triggers an immediate isolated agent turn with a specific prompt.
- Body: `{ "prompt": "string", "session": "isolated|main|<name>", "deliver_to": "feishu|telegram|...", "model": "optional_override" }`
- Auth: Same bearer token.
- Use case: External systems that need the agent to do something specific right now.

**Implementation notes:**
- Implemented as a lightweight HTTP server using aiohttp, running on a separate configurable port (default: 18790, config key: `webhook_port`).
- Shares the same event loop as the gateway if async, or runs in its own thread if sync.
- Rate-limited: max 60 requests/minute per endpoint.

---

## Phase 2: World Awareness

Gives the agent eyes and ears by monitoring external signals and feeding events into the Event Bus.

### 2.1 Feed Monitor Framework

A pluggable polling system where each monitor checks one external source.

**Base class:**

```python
class FeedMonitor(ABC):
    name: str
    interval: int  # seconds between polls
    config: dict

    @abstractmethod
    def poll(self) -> list[Event]:
        """Check source, return new events since last poll."""

    def setup(self) -> None:
        """Optional one-time initialization."""

    def teardown(self) -> None:
        """Optional cleanup."""
```

**MonitorRunner:**

```python
class MonitorRunner:
    def register(self, monitor: FeedMonitor) -> None
    def start(self) -> None    # spawns one thread per monitor
    def stop(self) -> None     # graceful shutdown
    def status(self) -> dict   # health check: last poll time, error count per monitor
```

Each monitor runs in its own thread with an independent polling loop. On each poll, returned events are published to the EventBus. Each monitor tracks its own "last seen" state (cursor, timestamp, or ID) to avoid duplicate events.

**Error handling**: If a monitor raises an exception, log it and back off exponentially (up to 5 min). After 10 consecutive failures, disable the monitor and emit a `monitor.disabled` event so the agent can inform the user.

### 2.2 Built-in Monitors

Listed in priority order matching user requirements.

#### Information Feeds (Priority: Highest)

**RSSMonitor**
- Polls RSS/Atom feeds via `feedparser`.
- Tracks `last_seen_id` per feed to emit only new items.
- Event type: `feed.new_item`
- Payload: `{ feed_label, title, url, summary, published }`
- Default interval: 600s (10 min).

**CryptoMonitor**
- Polls cryptocurrency price APIs (or leverages Crypto.com MCP tools if available).
- Configurable watchlist (e.g., `[BTC_USDT, ETH_USDT]`) and alert rules.
- Alert conditions: percentage change over time window, absolute threshold crossing.
- Event type: `market.price_alert`
- Payload: `{ symbol, current_price, change_pct, timeframe, condition_triggered }`
- Default interval: 300s (5 min).

**WeatherMonitor**
- Polls a weather API (OpenWeatherMap or similar).
- Emits daily forecast at configurable time + alerts for significant changes.
- Event type: `weather.forecast`, `weather.alert`
- Payload: `{ location, temperature, conditions, alert_type, severity }`
- Default interval: 1800s (30 min).

#### System/Device (Priority: High)

**SystemMonitor**
- Collects local system state via macOS APIs and shell commands.
- Tracks: idle time (via `ioreg`), active app/window title, battery level, screen on/off.
- Event types: `system.idle` (idle > threshold), `system.active` (returned from idle), `system.low_battery`, `system.app_changed`
- Default interval: 30s.

**FocusMonitor**
- Reads macOS Focus Mode status (Do Not Disturb, Work, Sleep, custom).
- Event type: `system.focus_changed`
- Payload: `{ mode, previous_mode }`
- Critical for knowing when NOT to interrupt.
- Default interval: 30s.

#### Code/Dev Tools (Priority: High)

**GitHubMonitor**
- Polls GitHub notifications API (or receives events via webhook → EventBus).
- Watches: PR review requests, CI failures, mentions, releases.
- Event types: `github.pr_review`, `github.ci_failed`, `github.mention`, `github.release`
- Payload: `{ repo, event_detail, url, actor }`
- Default interval: 120s.

**GitLocalMonitor**
- Watches local git repositories for uncommitted changes and stale branches.
- Emits event when uncommitted changes exist for longer than a configurable threshold.
- Event type: `git.uncommitted_stale`
- Payload: `{ repo_path, files_changed, idle_minutes }`
- Default interval: 300s.

#### Calendar (Priority: Medium)

**CalendarMonitor**
- Reads macOS Calendar via `icalBuddy` CLI tool or CalDAV API.
- Emits: upcoming event warnings (configurable lookahead), detected free blocks, scheduling conflicts.
- Event types: `calendar.upcoming`, `calendar.free_block`, `calendar.conflict`
- Payload: `{ event_title, start_time, end_time, location, attendees }`
- Default interval: 60s.

#### Email/Messaging (Priority: Medium)

**EmailMonitor**
- IMAP polling or Gmail API with Pub/Sub push (push events arrive via `/hooks/wake`).
- Classifies incoming email priority based on sender (contacts list) and keywords.
- Event type: `email.new`
- Payload: `{ sender, subject, priority_guess, snippet }`
- Default interval: 300s (polling mode).

**Note**: Feishu messages already flow through the existing FeishuChannel — no separate monitor needed.

### 2.3 Monitor Configuration (`monitors.yaml`)

Single configuration file for all monitors:

```yaml
monitors:
  rss:
    enabled: true
    interval: 600
    feeds:
      - url: "https://example.com/feed.xml"
        label: "tech-news"
      - url: "https://another.com/rss"
        label: "ai-research"

  crypto:
    enabled: true
    interval: 300
    watchlist: [BTC_USDT, ETH_USDT]
    alerts:
      - condition: "price_change_1h > 3%"
        priority: high
      - condition: "price < 50000"
        priority: normal

  weather:
    enabled: true
    interval: 1800
    location: "auto"  # or city name / coordinates
    api_key_env: "WEATHER_API_KEY"

  system:
    enabled: true
    interval: 30
    idle_threshold_minutes: 15
    track: [idle_time, active_app, focus_mode, battery]

  github:
    enabled: true
    interval: 120
    token_env: "GITHUB_TOKEN"
    repos: []  # empty = all notifications
    watch: [ci_failed, pr_review_requested, mention]

  git_local:
    enabled: true
    interval: 300
    repos:
      - path: "~/DEV/side-projects/picoclaw"
    stale_threshold_minutes: 60

  calendar:
    enabled: true
    interval: 60
    lookahead_minutes: 15
    source: icalbuddy  # or caldav

  email:
    enabled: false  # opt-in
    interval: 300
    provider: gmail  # or imap
    priority_senders: []
```

### 2.4 Event Priority Classification

Events from monitors carry a priority that determines routing through the EventBus:

| Priority | Routing | Example |
|---|---|---|
| `CRITICAL` | Immediate delivery, bypasses quiet hours | CI failure on production branch |
| `HIGH` | Immediate EventBus callback, next available agent turn | Price alert threshold crossed, urgent email |
| `NORMAL` | Batched for next heartbeat triage | RSS item, upcoming meeting, weather forecast |
| `LOW` | Batched, dropped if batch exceeds 20 events | Battery update, routine weather, app change |

Monitors assign default priorities. Users can override per-event-type in `monitors.yaml`. Standing orders can also override priority for specific event types they care about.

---

## Phase 3: Adaptive Intelligence

Makes the agent feel like a thoughtful friend by learning patterns and adapting behavior.

### 3.1 Layered Memory with Decay

Evolves the existing `MemoryStore` into three explicit tiers with different lifespans.

| Tier | Scope | Decay | Storage | Example |
|---|---|---|---|---|
| **Working** | Today | Expires at midnight | In-memory + daily JSONL (existing) | "User is debugging auth issue" |
| **Episodic** | This week | Half-life ~3 days | Weekly JSONL files | "User had tense meeting Monday" |
| **Profile** | Permanent | No decay | `PROFILE.md` per agent | "User prefers morning check-ins" |

**Memory entry schema change:**

```python
@dataclass
class MemoryEntry:
    id: str
    timestamp: float
    text: str
    source: str        # "auto", "user", "consolidation"
    agent_id: str
    tier: str          # "working", "episodic", "profile"  (NEW)
    access_count: int  # times retrieved in search results    (NEW)
    last_accessed: float  # for decay calculation             (NEW)
```

**Promotion logic (daily consolidation job):**
- Runs as an internal cron job at end of day (e.g., 23:55 in user's timezone).
- Reviews today's working memories.
- Uses LLM to identify facts worth keeping: "Which of these facts would be useful to remember next week?"
- Promoted facts get `tier: "episodic"` and are written to the weekly file.
- De-duplicated against existing episodic memories (reusing existing similarity threshold of 0.85).

**Promotion logic (weekly consolidation job):**
- Runs Sunday night.
- Reviews this week's episodic memories.
- Facts that appeared multiple times OR were accessed frequently get promoted to profile.
- Profile entries are written to `PROFILE.md` in structured format.
- LLM summarizes and merges related profile entries to prevent bloat.

**Demotion:**
- Episodic memories naturally decay via the existing time-decay scoring in `MemoryStore.search()`.
- No explicit deletion — low-scoring memories simply stop appearing in search results.
- Working memory from previous days is archived but not loaded into active search index.

### 3.2 Interaction Pattern Tracker

Lightweight statistical model of user behavior — no ML training required.

**Interface:**

```python
class PatternTracker:
    def record_interaction(
        self,
        timestamp: float,
        channel: str,
        response_time_seconds: float | None,
        message_length: int,
        sentiment_signal: float,  # -1 to 1, from heuristic
    ) -> None

    def get_receptivity(self, hour: int, day_of_week: int) -> float
        # Returns 0.0 - 1.0 based on historical response patterns

    def get_preferred_channel(self, hour: int, day_of_week: int) -> str | None
        # Most-used channel at this time, or None if insufficient data

    def get_response_style(self) -> dict
        # { avg_length: int, formality: float, emoji_frequency: float }

    def get_engagement_by_topic(self) -> dict[str, float]
        # topic category -> engagement score
```

**What it tracks:**

- **Timing patterns**: 24x7 grid of response rates and latencies. Each cell is a moving average over the last 4 weeks. Receptivity = response_rate * (1 / avg_latency_normalized).
- **Channel preferences**: Per-hour-per-day counts of which channel the user interacts on.
- **Conversation style**: Moving average over last 50 interactions of message length, question frequency, emoji usage.
- **Engagement signals**: Per-event-category engagement rate (did user respond/engage vs ignore).

**Storage**: Single `patterns.json` file updated after each interaction. Contains only aggregated statistics, no raw conversation data.

**Cold start**: For the first 2 weeks (insufficient data), falls back to the user-defined rules from Phase 1 (active hours, quiet hours). After 50+ interactions, learned patterns start influencing decisions.

### 3.3 Adaptive Tone Engine

Modulates agent communication style by injecting dynamic context into the system prompt. No separate LLM call — the existing model adapts naturally.

**PromptBuilder injection (new section):**

```
## Current Interaction Context
- Time: {day_of_week} {time}
- User receptivity at this hour: {receptivity_score} ({receptivity_label})
- Recent interaction style: {style_summary}
- User activity: {activity_summary}
- Suggested tone: {tone_recommendation}
- Last proactive message: {time_since_last_proactive}
- Proactive messages today: {count}/{daily_budget}
```

**Tone recommendation logic:**

| Signal | Recommendation |
|---|---|
| High receptivity + long messages from user | Conversational, detailed |
| High receptivity + short messages | Concise and direct |
| Low receptivity | Minimal, only urgent items |
| User idle > 3 hours + high receptivity history | Gentle check-in ("Hey, taking a break?") |
| User just returned from idle | Welcome back, brief summary of what happened |
| Multiple ignored messages | Back off, reduce proactive frequency |

### 3.4 Notification Fatigue Prevention

Rate limiter preventing the agent from becoming annoying.

**Controls:**

| Control | Default | Configurable |
|---|---|---|
| Daily budget | 10 proactive messages/day | Yes, in config |
| Cooldown | 30 min between proactive messages | Yes |
| Ignore penalty | 3 ignored in a row → 50% frequency reduction | Yes |
| Category quotas | 3 market, 2 weather, 5 code alerts/day | Yes, per category |
| Recovery | User-initiated message resets cooldown and ignore counter | Automatic |

**Budget tracking**: Stored in-memory, reset at midnight. Injected into the heartbeat triage prompt so the agent can make informed decisions about what to spend its remaining budget on.

**Ignore detection**: A proactive message is "ignored" if the user doesn't respond within 2x their average response time for that channel/hour. PatternTracker provides the baseline.

### 3.5 Sentiment Signal (Lightweight)

Heuristic-based mood signal — no LLM needed.

**Signals:**

| Signal | Detection | Interpretation |
|---|---|---|
| Message length delta | Current length vs 20-message moving average | < 50% average → possibly busy/frustrated |
| Response latency | Current vs average for this hour | > 2x average → busy or disengaged |
| Explicit keywords | "busy", "later", "not now", "stop", "quiet" | Back off immediately, extend cooldown to 2 hours |
| Engagement depth | Follow-up questions, multi-turn conversation | Interested, can increase proactive frequency |
| Single-word replies | "ok", "fine", "sure", "k" | Disengaged, reduce verbosity |

**Output**: A float from -1 (disengaged/frustrated) to +1 (engaged/receptive), fed into PatternTracker and the tone engine.

---

## Phase 4: Multi-Channel Smart Routing

The agent picks the right channel, at the right time, with the right urgency.

### 4.1 Channel Registry

Extends the existing `ChannelManager` with metadata about each channel's capabilities.

**Channel metadata schema:**

```yaml
channels:
  cli:
    type: cli
    capabilities: [text, code_blocks, interactive]
    availability: session_only
    urgency_ceiling: normal
    push_capable: false

  feishu:
    type: feishu
    capabilities: [text, rich_cards, buttons]
    availability: always
    urgency_ceiling: critical
    push_capable: true

  telegram:
    type: telegram
    capabilities: [text, markdown, buttons, voice_notes]
    availability: always
    urgency_ceiling: critical
    push_capable: true

  websocket:
    type: websocket
    capabilities: [text, json, streaming]
    availability: session_only
    urgency_ceiling: normal
    push_capable: false
```

**Key properties:**
- `availability`: `always` (push-capable) vs `session_only` (connected sessions only).
- `urgency_ceiling`: Maximum urgency level this channel should handle.
- `push_capable`: Can deliver unprompted messages when user isn't actively using it.

### 4.2 Delivery Router

New component between agent output and the existing `DeliveryQueue`.

**Interface:**

```python
class DeliveryRouter:
    def route(
        self,
        message: str,
        urgency: Priority,
        context: dict,  # event source, category, etc.
    ) -> tuple[str, str] | None:
        """Returns (channel_name, peer_id) or None to defer."""
```

**Routing decision waterfall:**

1. **Explicit rules** — user-defined rules in `routing_rules.yaml` always win.
2. **Urgency match** — filter channels where `urgency_ceiling >= message urgency`.
3. **Availability filter** — remove channels where user isn't reachable (CLI closed, WebSocket disconnected).
4. **Pattern preference** — from PatternTracker, which channel does the user typically use at this time?
5. **Fallback** — if no channel available, queue for next heartbeat retry.

### 4.3 Routing Rules (`routing_rules.yaml`)

User-defined overrides for delivery routing:

```yaml
rules:
  - name: quiet-hours
    when: "time between 23:00 and 07:00"
    action: hold
    except: [critical]

  - name: work-hours-feishu
    when: "time between 09:00 and 18:00"
    channel: feishu

  - name: code-to-cli
    when: "event.source in [github, git_local]"
    channel: cli
    fallback: feishu

  - name: market-alerts
    when: "event.type == market.price_alert"
    channel: telegram
```

**Rule evaluation**: Rules are evaluated top-to-bottom. First matching rule wins. If no rule matches, fall through to the automatic waterfall.

**Rule condition language**: Simple expression syntax supporting:
- `time between HH:MM and HH:MM`
- `day in [mon, tue, ...]`
- `event.source in [...]`
- `event.type == ...`
- `event.priority in [...]`
- Boolean combinators: `and`, `or`, `not`

### 4.4 New Channel Adapters

**TelegramChannel** (high priority):
- Uses Telegram Bot API via `python-telegram-bot` library.
- Supports: markdown v2 formatting, inline keyboards (for confirm/dismiss actions), photo/document sending.
- Webhook mode (preferred) or long-polling mode.
- Follows existing `Channel` base class: `start()`, `stop()`, `send()`, message callback.

**DiscordChannel** (secondary):
- Uses `discord.py` library.
- Supports: embeds with color-coded urgency, reaction-based responses, thread creation for complex topics.
- Follows existing `Channel` base class.

Both adapters are optional — installed via extras (`pip install picoclaw[telegram]`, `pip install picoclaw[discord]`).

### 4.5 Message Formatter

Thin formatting layer that adapts agent output per channel.

```python
class MessageFormatter(ABC):
    @abstractmethod
    def format(self, message: str, urgency: Priority, actions: list[Action] | None) -> Any:
        """Format message for the target channel."""
```

**Per-channel formatters:**

| Channel | Formatting |
|---|---|
| CLI | ANSI colors, box-drawing for structured cards |
| Feishu | Rich interactive cards with action buttons |
| Telegram | Markdown v2, inline keyboards for confirm/dismiss |
| WebSocket | Raw JSON for custom frontends |
| Discord | Embeds with color-coded urgency borders |

Each formatter is a small class (~50 lines). The `DeliveryRouter` selects the appropriate formatter based on the target channel.

---

## Integration with Existing Picoclaw

### What Changes

| Existing Component | Change |
|---|---|
| `HeartbeatService` | Enhanced with event drain + standing order evaluation + triage prompt |
| `CronService` | Standing orders with `trigger: cron(...)` create cron jobs automatically |
| `MemoryStore` | Add `tier`, `access_count`, `last_accessed` fields to entries |
| `MemoryExtractor` | Add daily/weekly consolidation jobs for tier promotion |
| `PromptBuilder` | Inject interaction context section (tone, receptivity, budget) |
| `DeliveryQueue` | Sits behind new `DeliveryRouter` for smart channel selection |
| `ChannelManager` | Extended with channel metadata (capabilities, availability) |
| `Gateway` | Add HTTP webhook endpoints alongside existing WebSocket |
| `cli/main.py` | Wire up new components: EventBus, MonitorRunner, StandingOrderManager, PatternTracker, DeliveryRouter |

### What Stays the Same

- `AgentLoop` — no changes, it just receives better prompts.
- `SessionStore` — no schema changes.
- `CommandQueue` / `LaneQueue` — existing lane system handles all new workloads.
- `Router` — core routing logic unchanged, just receives events from more sources.
- Tool safety framework — unchanged.
- Existing channels (CLI, Feishu, WebSocket) — enhanced with metadata but backward compatible.

### New Components

| Component | Location | Purpose |
|---|---|---|
| `EventBus` | `picoclaw/events/bus.py` | In-process pub/sub |
| `Event` | `picoclaw/events/types.py` | Event dataclass + Priority enum |
| `StandingOrderManager` | `picoclaw/proactive/orders.py` | Parse and manage standing orders |
| `MonitorRunner` | `picoclaw/monitors/runner.py` | Polling loop manager |
| `FeedMonitor` (base) | `picoclaw/monitors/base.py` | Abstract monitor class |
| 8 built-in monitors | `picoclaw/monitors/builtin/` | RSS, crypto, weather, system, focus, GitHub, git, calendar, email |
| `PatternTracker` | `picoclaw/adaptive/patterns.py` | Interaction statistics |
| `ToneEngine` | `picoclaw/adaptive/tone.py` | Context injection for adaptive tone |
| `FatigueGuard` | `picoclaw/adaptive/fatigue.py` | Notification rate limiting |
| `SentimentSignal` | `picoclaw/adaptive/sentiment.py` | Lightweight mood heuristic |
| `DeliveryRouter` | `picoclaw/delivery/router.py` | Smart channel selection |
| `RoutingRule` | `picoclaw/delivery/rules.py` | Rule parsing and evaluation |
| `MessageFormatter` | `picoclaw/delivery/formatter.py` | Per-channel output formatting |
| `TelegramChannel` | `picoclaw/channels/telegram.py` | Telegram adapter |
| `DiscordChannel` | `picoclaw/channels/discord.py` | Discord adapter |

### New Configuration Files

| File | Purpose |
|---|---|
| `STANDING_ORDERS.md` | Agent autonomous authority definitions |
| `PROFILE.md` | Long-term user profile (auto-maintained) |
| `monitors.yaml` | Feed monitor configuration |
| `routing_rules.yaml` | Delivery routing rules |
| `channels.yaml` | Channel metadata and capabilities |
| `patterns.json` | Learned interaction patterns (auto-generated) |

---

## Phase Dependencies

```
Phase 1 ← no dependencies (builds on existing picoclaw)
Phase 2 ← Phase 1 (monitors publish to EventBus)
Phase 3 ← Phase 1 (PatternTracker informs heartbeat triage)
Phase 4 ← Phase 1 + Phase 3 (DeliveryRouter uses PatternTracker)
```

Phase 2 and Phase 3 can be built in parallel after Phase 1 is complete. Phase 4 depends on both.

---

## Success Criteria

1. **The agent initiates at least 3 meaningful conversations per day** without being prompted.
2. **< 20% of proactive messages are dismissed/ignored** (measured over 2 weeks).
3. **User doesn't feel spammed** — fatigue guard keeps notifications within budget.
4. **The agent knows when NOT to talk** — quiet hours, focus mode, and ignore penalties work correctly.
5. **Channel routing feels natural** — urgent things arrive on push-capable channels, casual updates wait for active sessions.
6. **The agent's tone matches the user's energy** — concise when user is busy, conversational when user is relaxed.
