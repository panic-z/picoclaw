# Resilience System Design

> When one call fails, rotate and retry.

## Overview

Add a 3-layer retry system for LLM API calls with error classification, profile rotation (single key now, extensible), overflow recovery, and fallback models.

## Requirements

1. **Error classification** — Categorize exceptions into rate_limit, auth, timeout, billing, overflow, unknown
2. **Profile management** — Single API key per provider now, architected for future multi-key rotation
3. **3-layer retry onion** — Layer 1: profile rotation, Layer 2: overflow recovery, Layer 3: tool-use loop
4. **Fallback models** — When primary model exhausts retries, try cheaper models (e.g., gpt-4o → gpt-4o-mini)
5. **Overflow recovery** — Absorb ContextGuard logic into ResilienceRunner
6. **Observability** — `/resilience` stats, `/simulate-failure` for testing
7. **Retry limits** — Match claw0: BASE_RETRY=24, PER_PROFILE=8, cap=160

## Architecture

```
    Profile: [api_key]
         |
    for each non-cooldown profile:          LAYER 1: Profile Rotation
         |
    create client(profile.api_key)
         |
    for compact_attempt in 0..2:            LAYER 2: Overflow Recovery
         |
    _run_attempt(client, model, ...)        LAYER 3: Tool-Use Loop
         |              |
       success       exception
         |              |
    mark_success    classify_failure()
    return result       |
                   overflow? --> compact, retry Layer 2
                   auth/rate? -> mark_failure, break to Layer 1
                   timeout?  --> mark_failure(60s), break to Layer 1
                        |
                   all profiles exhausted?
                        |
                   try fallback models
                        |
                   all fallbacks failed?
                        |
                   raise RuntimeError
```

## Components

### 1. Error Classification (`picoclaw/resilience/classifier.py`)

```python
class FailoverReason(Enum):
    rate_limit = "rate_limit"   # 429, "rate" in message
    auth = "auth"               # 401, "key", "auth"
    timeout = "timeout"         # "timeout", "timed out"
    billing = "billing"         # 402, "quota", "billing"
    overflow = "overflow"       # "context", "token"
    unknown = "unknown"         # anything else

COOLDOWNS = {
    FailoverReason.rate_limit: 120.0,
    FailoverReason.auth: 300.0,
    FailoverReason.timeout: 60.0,
    FailoverReason.billing: 300.0,
    FailoverReason.unknown: 30.0,
}

def classify_failure(exc: Exception) -> FailoverReason:
    """Examine exception message and status codes to categorize the failure."""
    msg = str(exc).lower()
    if "rate" in msg or "429" in msg:
        return FailoverReason.rate_limit
    if "auth" in msg or "401" in msg or "key" in msg:
        return FailoverReason.auth
    if "timeout" in msg or "timed out" in msg:
        return FailoverReason.timeout
    if "billing" in msg or "quota" in msg or "402" in msg:
        return FailoverReason.billing
    if "context" in msg or "token" in msg or "overflow" in msg:
        return FailoverReason.overflow
    return FailoverReason.unknown
```

### 2. Profile Management (`picoclaw/resilience/profiles.py`)

```python
@dataclass
class AuthProfile:
    api_key: str
    provider: str  # "openai" or "anthropic"
    cooldown_until: float = 0.0
    failure_reason: str | None = None
    last_good_at: float = 0.0

class ProfileManager:
    def __init__(self, profiles: list[AuthProfile]):
        self.profiles = profiles
    
    def select_profile(self, provider: str) -> AuthProfile | None:
        """Return first non-cooldown profile for provider, or None."""
        now = time.time()
        for profile in self.profiles:
            if profile.provider == provider and now >= profile.cooldown_until:
                return profile
        return None
    
    def mark_failure(self, profile: AuthProfile, reason: FailoverReason, cooldown_seconds: float) -> None:
        """Put profile on cooldown."""
        profile.cooldown_until = time.time() + cooldown_seconds
        profile.failure_reason = reason.value
    
    def mark_success(self, profile: AuthProfile) -> None:
        """Clear failure state, update last_good_at."""
        profile.failure_reason = None
        profile.last_good_at = time.time()
    
    def get_cooldown_status(self) -> list[dict]:
        """Return cooldown status for all profiles (for /resilience cooldowns)."""
        now = time.time()
        return [
            {
                "provider": p.provider,
                "on_cooldown": now < p.cooldown_until,
                "remaining": max(0, p.cooldown_until - now),
                "reason": p.failure_reason,
            }
            for p in self.profiles
        ]
```

### 3. Resilience Runner (`picoclaw/resilience/runner.py`)

The 3-layer retry onion.

```python
MAX_OVERFLOW_COMPACTION = 3
BASE_RETRY = 24
PER_PROFILE = 8

class ResilienceRunner:
    def __init__(
        self,
        profile_manager: ProfileManager,
        provider_factory: Callable[[str, str], LLMProvider],  # (api_key, model) -> provider
        model_id: str,
        fallback_models: list[str],
        max_iterations: int = 20,
    ):
        self.profile_manager = profile_manager
        self.provider_factory = provider_factory
        self.model_id = model_id
        self.fallback_models = fallback_models
        self.max_iterations = max_iterations
        self.stats = ResilienceStats()
    
    def run(
        self,
        provider_name: str,
        system: str,
        messages: list[Message],
        tools: list[Tool],
    ) -> tuple[Message, list[Message]]:
        """Execute with full resilience: profile rotation, overflow recovery, fallbacks."""
        
        models_to_try = [self.model_id] + self.fallback_models
        
        for model in models_to_try:
            result = self._try_model(provider_name, model, system, messages, tools)
            if result is not None:
                return result
        
        raise RuntimeError("all profiles and fallbacks exhausted")
    
    def _try_model(self, provider_name, model, system, messages, tools):
        """LAYER 1: Profile rotation for a single model."""
        profiles = [p for p in self.profile_manager.profiles if p.provider == provider_name]
        
        for _rotation in range(len(profiles)):
            profile = self.profile_manager.select_profile(provider_name)
            if profile is None:
                break
            
            provider = self.provider_factory(profile.api_key, model)
            result = self._try_with_overflow_recovery(provider, profile, system, messages, tools)
            if result is not None:
                return result
        
        return None  # all profiles exhausted for this model
    
    def _try_with_overflow_recovery(self, provider, profile, system, messages, tools):
        """LAYER 2: Overflow recovery with compaction."""
        layer2_messages = list(messages)
        
        for compact_attempt in range(MAX_OVERFLOW_COMPACTION):
            try:
                # LAYER 3: Tool-use loop
                result, layer2_messages = self._run_attempt(provider, system, layer2_messages, tools)
                self.profile_manager.mark_success(profile)
                self.stats.total_successes += 1
                return result, layer2_messages
            
            except Exception as exc:
                self.stats.total_attempts += 1
                reason = classify_failure(exc)
                self.stats.record_failure(reason)
                
                if reason == FailoverReason.overflow:
                    self.stats.compactions += 1
                    if compact_attempt == 0:
                        layer2_messages = self._truncate_tool_results(layer2_messages)
                    else:
                        layer2_messages = self._compact_history(layer2_messages, provider)
                    continue  # retry Layer 2
                
                else:
                    cooldown = COOLDOWNS.get(reason, 30.0)
                    self.profile_manager.mark_failure(profile, reason, cooldown)
                    return None  # break to Layer 1
        
        return None  # overflow recovery exhausted
    
    def _run_attempt(self, provider, system, messages, tools):
        """LAYER 3: Tool-use loop (single attempt)."""
        SimulatedFailure.check_and_raise()  # for testing
        
        current_messages = list(messages)
        iteration = 0
        
        while iteration < self.max_iterations:
            iteration += 1
            response = provider.chat(current_messages, tools)
            current_messages.append(response)
            
            if not response.tool_calls:
                return response, current_messages
            
            # Execute tools and continue
            tool_results = self._execute_tools(response.tool_calls)
            current_messages.append(Message(role="user", content=None, tool_results=tool_results))
        
        raise RuntimeError("Tool-use loop exceeded max iterations")
    
    def _truncate_tool_results(self, messages: list[Message]) -> list[Message]:
        """Truncate large tool results (>10KB) to reduce token count."""
        # Move logic from ContextGuard
        ...
    
    def _compact_history(self, messages: list[Message], provider: LLMProvider) -> list[Message]:
        """Summarize older messages via LLM call."""
        # Move logic from ContextGuard
        ...
```

### 4. Fallback Models (`picoclaw/resilience/fallback.py`)

```python
FALLBACK_CHAINS = {
    # OpenAI
    "gpt-4o": ["gpt-4o-mini"],
    "gpt-4-turbo": ["gpt-4o-mini"],
    "gpt-4o-mini": [],
    
    # Anthropic
    "claude-sonnet-4-20250514": ["claude-3-haiku-20240307"],
    "claude-3-5-sonnet-20241022": ["claude-3-haiku-20240307"],
    "claude-3-haiku-20240307": [],
}

def get_fallback_chain(model: str) -> list[str]:
    """Return fallback models for a given primary model."""
    # Check env override first
    if override := os.getenv("PICOCLAW_FALLBACK_MODELS"):
        return [m.strip() for m in override.split(",") if m.strip()]
    return FALLBACK_CHAINS.get(model, [])
```

### 5. Stats & Simulation (`picoclaw/resilience/stats.py`)

```python
@dataclass
class ResilienceStats:
    total_attempts: int = 0
    total_successes: int = 0
    failures_by_reason: dict[str, int] = field(default_factory=dict)
    fallback_uses: int = 0
    compactions: int = 0
    
    def record_failure(self, reason: FailoverReason) -> None:
        self.failures_by_reason[reason.value] = self.failures_by_reason.get(reason.value, 0) + 1
    
    def summary(self) -> str:
        return f"""Resilience stats:
  Attempts: {self.total_attempts}
  Successes: {self.total_successes}
  Failures: {self.failures_by_reason}
  Fallback uses: {self.fallback_uses}
  Compactions: {self.compactions}"""


class SimulatedFailure:
    _armed: FailoverReason | None = None
    
    @classmethod
    def arm(cls, reason: FailoverReason) -> None:
        cls._armed = reason
    
    @classmethod
    def check_and_raise(cls) -> None:
        if cls._armed:
            reason = cls._armed
            cls._armed = None
            raise SimulatedError(f"Simulated {reason.value} failure")


class SimulatedError(Exception):
    pass
```

## Integration Points

### AgentLoop Changes

```python
# Before
response = self.provider.chat(messages, tools)

# After
response, messages = self.resilience_runner.run(
    provider_name=self.provider_name,
    system=system_prompt,
    messages=messages,
    tools=tools,
)
```

### AgentManager Changes

- Create `ProfileManager` with profiles from config
- Create `ResilienceRunner` for each agent
- Pass runner to `AgentLoop`

### ContextGuard Changes

- Remove `guard_api_call()` method (replaced by ResilienceRunner)
- Keep `get_context_usage()` and `TokenCounter` for `/context` command
- Becomes simpler utility class

### Slash Commands

Add to `picoclaw/sessions/commands.py`:

| Command | Description |
|---------|-------------|
| `/resilience` | Show stats summary |
| `/resilience cooldowns` | Show cooldown state for each profile |
| `/resilience fallback` | Show configured fallback chain |
| `/simulate-failure <type>` | Arm synthetic failure (rate_limit, auth, timeout, overflow) |

## File Structure

```
picoclaw/resilience/
├── __init__.py
├── classifier.py    # FailoverReason, classify_failure(), COOLDOWNS
├── profiles.py      # AuthProfile, ProfileManager
├── runner.py        # ResilienceRunner (3-layer onion)
├── fallback.py      # FALLBACK_CHAINS, get_fallback_chain()
└── stats.py         # ResilienceStats, SimulatedFailure, SimulatedError
```

## Modified Files

- `picoclaw/agents/manager.py` — create ProfileManager, ResilienceRunner
- `picoclaw/core/loop.py` — use ResilienceRunner instead of direct provider calls
- `picoclaw/sessions/guard.py` — simplify, remove retry logic
- `picoclaw/sessions/commands.py` — add `/resilience` and `/simulate-failure`
- `picoclaw/cli/main.py` — wire up resilience system

## Testing Strategy

1. **Unit tests** for each component:
   - `test_classifier.py` — error classification
   - `test_profiles.py` — cooldown logic
   - `test_runner.py` — 3-layer retry behavior
   - `test_fallback.py` — fallback chain resolution

2. **Integration tests**:
   - Simulated failures trigger correct retry behavior
   - Overflow triggers compaction
   - Fallback models used when primary exhausted

3. **Manual E2E**:
   - `/simulate-failure rate_limit` then send message
   - Verify `/resilience` shows failure stats
   - Verify `/resilience cooldowns` shows cooldown state
