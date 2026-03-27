# Resilience System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 3-layer retry system for LLM API calls with error classification, overflow recovery, and fallback models.

**Architecture:** ResilienceRunner wraps all LLM calls with Layer 1 (profile rotation), Layer 2 (overflow recovery), Layer 3 (tool-use loop).

**Tech Stack:** Python dataclasses, enums, threading for cooldowns

---

## Task 1: Error Classification

**Files:**
- Create: `picoclaw/resilience/__init__.py`
- Create: `picoclaw/resilience/classifier.py`
- Test: `tests/test_resilience_classifier.py`

- [ ] **Step 1: Create package and write test**

```python
# tests/test_resilience_classifier.py
import pytest
from picoclaw.resilience import FailoverReason, classify_failure

def test_classify_rate_limit():
    exc = Exception("Rate limit exceeded (429)")
    assert classify_failure(exc) == FailoverReason.rate_limit

def test_classify_auth():
    exc = Exception("Invalid API key (401)")
    assert classify_failure(exc) == FailoverReason.auth

def test_classify_timeout():
    exc = Exception("Request timed out")
    assert classify_failure(exc) == FailoverReason.timeout

def test_classify_overflow():
    exc = Exception("Context length exceeded")
    assert classify_failure(exc) == FailoverReason.overflow

def test_classify_unknown():
    exc = Exception("Something weird happened")
    assert classify_failure(exc) == FailoverReason.unknown
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_resilience_classifier.py -v`
Expected: FAIL with import error

- [ ] **Step 3: Implement classifier**

```python
# picoclaw/resilience/__init__.py
from .classifier import FailoverReason, classify_failure, COOLDOWNS

__all__ = ["FailoverReason", "classify_failure", "COOLDOWNS"]
```

```python
# picoclaw/resilience/classifier.py
from enum import Enum

class FailoverReason(Enum):
    rate_limit = "rate_limit"
    auth = "auth"
    timeout = "timeout"
    billing = "billing"
    overflow = "overflow"
    unknown = "unknown"

COOLDOWNS = {
    FailoverReason.rate_limit: 120.0,
    FailoverReason.auth: 300.0,
    FailoverReason.timeout: 60.0,
    FailoverReason.billing: 300.0,
    FailoverReason.unknown: 30.0,
}

def classify_failure(exc: Exception) -> FailoverReason:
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

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_resilience_classifier.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add picoclaw/resilience/ tests/test_resilience_classifier.py
git commit -m "feat(resilience): add error classification"
```

---

## Task 2: Profile Management

**Files:**
- Create: `picoclaw/resilience/profiles.py`
- Modify: `picoclaw/resilience/__init__.py`
- Test: `tests/test_resilience_profiles.py`

- [ ] **Step 1: Write tests**

```python
# tests/test_resilience_profiles.py
import time
import pytest
from picoclaw.resilience import AuthProfile, ProfileManager, FailoverReason

def test_select_profile_returns_available():
    profiles = [AuthProfile(api_key="key1", provider="openai")]
    mgr = ProfileManager(profiles)
    assert mgr.select_profile("openai") is not None

def test_select_profile_skips_cooldown():
    profile = AuthProfile(api_key="key1", provider="openai", cooldown_until=time.time() + 100)
    mgr = ProfileManager([profile])
    assert mgr.select_profile("openai") is None

def test_mark_failure_sets_cooldown():
    profile = AuthProfile(api_key="key1", provider="openai")
    mgr = ProfileManager([profile])
    mgr.mark_failure(profile, FailoverReason.rate_limit, 60.0)
    assert profile.cooldown_until > time.time()
    assert profile.failure_reason == "rate_limit"

def test_mark_success_clears_failure():
    profile = AuthProfile(api_key="key1", provider="openai", failure_reason="rate_limit")
    mgr = ProfileManager([profile])
    mgr.mark_success(profile)
    assert profile.failure_reason is None
    assert profile.last_good_at > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_resilience_profiles.py -v`
Expected: FAIL

- [ ] **Step 3: Implement profiles**

```python
# picoclaw/resilience/profiles.py
import time
from dataclasses import dataclass, field
from .classifier import FailoverReason

@dataclass
class AuthProfile:
    api_key: str
    provider: str
    cooldown_until: float = 0.0
    failure_reason: str | None = None
    last_good_at: float = 0.0

class ProfileManager:
    def __init__(self, profiles: list[AuthProfile]):
        self.profiles = profiles

    def select_profile(self, provider: str) -> AuthProfile | None:
        now = time.time()
        for profile in self.profiles:
            if profile.provider == provider and now >= profile.cooldown_until:
                return profile
        return None

    def mark_failure(self, profile: AuthProfile, reason: FailoverReason, cooldown_seconds: float) -> None:
        profile.cooldown_until = time.time() + cooldown_seconds
        profile.failure_reason = reason.value

    def mark_success(self, profile: AuthProfile) -> None:
        profile.failure_reason = None
        profile.last_good_at = time.time()

    def get_cooldown_status(self) -> list[dict]:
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

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/resilience/__init__.py
from .classifier import FailoverReason, classify_failure, COOLDOWNS
from .profiles import AuthProfile, ProfileManager

__all__ = ["FailoverReason", "classify_failure", "COOLDOWNS", "AuthProfile", "ProfileManager"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_resilience_profiles.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/resilience/ tests/test_resilience_profiles.py
git commit -m "feat(resilience): add profile management"
```

---

## Task 3: Stats and Simulation

**Files:**
- Create: `picoclaw/resilience/stats.py`
- Modify: `picoclaw/resilience/__init__.py`
- Test: `tests/test_resilience_stats.py`

- [ ] **Step 1: Write tests**

```python
# tests/test_resilience_stats.py
import pytest
from picoclaw.resilience import ResilienceStats, SimulatedFailure, FailoverReason

def test_stats_record_failure():
    stats = ResilienceStats()
    stats.record_failure(FailoverReason.rate_limit)
    stats.record_failure(FailoverReason.rate_limit)
    assert stats.failures_by_reason["rate_limit"] == 2

def test_simulated_failure_arms_and_raises():
    SimulatedFailure.arm(FailoverReason.timeout)
    with pytest.raises(Exception) as exc_info:
        SimulatedFailure.check_and_raise()
    assert "timeout" in str(exc_info.value).lower()

def test_simulated_failure_clears_after_raise():
    SimulatedFailure.arm(FailoverReason.auth)
    try:
        SimulatedFailure.check_and_raise()
    except:
        pass
    SimulatedFailure.check_and_raise()  # should not raise
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_resilience_stats.py -v`
Expected: FAIL

- [ ] **Step 3: Implement stats**

```python
# picoclaw/resilience/stats.py
from dataclasses import dataclass, field
from .classifier import FailoverReason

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


class SimulatedError(Exception):
    pass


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
```

- [ ] **Step 4: Update __init__.py**

```python
# picoclaw/resilience/__init__.py
from .classifier import FailoverReason, classify_failure, COOLDOWNS
from .profiles import AuthProfile, ProfileManager
from .stats import ResilienceStats, SimulatedFailure, SimulatedError

__all__ = [
    "FailoverReason", "classify_failure", "COOLDOWNS",
    "AuthProfile", "ProfileManager",
    "ResilienceStats", "SimulatedFailure", "SimulatedError",
]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_resilience_stats.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/resilience/ tests/test_resilience_stats.py
git commit -m "feat(resilience): add stats and failure simulation"
```

---

## Task 4: Fallback Chain

**Files:**
- Create: `picoclaw/resilience/fallback.py`
- Modify: `picoclaw/resilience/__init__.py`
- Test: `tests/test_resilience_fallback.py`

- [ ] **Step 1: Write tests**

```python
# tests/test_resilience_fallback.py
from picoclaw.resilience import get_fallback_chain

def test_fallback_gpt4o():
    chain = get_fallback_chain("gpt-4o")
    assert "gpt-4o-mini" in chain

def test_fallback_sonnet():
    chain = get_fallback_chain("claude-sonnet-4-20250514")
    assert len(chain) > 0

def test_fallback_unknown_model():
    chain = get_fallback_chain("unknown-model")
    assert chain == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_resilience_fallback.py -v`
Expected: FAIL

- [ ] **Step 3: Implement fallback**

```python
# picoclaw/resilience/fallback.py
import os

FALLBACK_CHAINS = {
    "gpt-4o": ["gpt-4o-mini"],
    "gpt-4-turbo": ["gpt-4o-mini"],
    "gpt-4o-mini": [],
    "claude-sonnet-4-20250514": ["claude-3-haiku-20240307"],
    "claude-3-5-sonnet-20241022": ["claude-3-haiku-20240307"],
    "claude-3-haiku-20240307": [],
}

def get_fallback_chain(model: str) -> list[str]:
    if override := os.getenv("PICOCLAW_FALLBACK_MODELS"):
        return [m.strip() for m in override.split(",") if m.strip()]
    return FALLBACK_CHAINS.get(model, [])
```

- [ ] **Step 4: Update __init__.py**

Add to exports: `from .fallback import get_fallback_chain, FALLBACK_CHAINS`

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_resilience_fallback.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/resilience/ tests/test_resilience_fallback.py
git commit -m "feat(resilience): add fallback chain"
```

---

## Task 5: ResilienceRunner Core

**Files:**
- Create: `picoclaw/resilience/runner.py`
- Modify: `picoclaw/resilience/__init__.py`
- Test: `tests/test_resilience_runner.py`

- [ ] **Step 1: Write basic tests**

```python
# tests/test_resilience_runner.py
import pytest
from unittest.mock import MagicMock
from picoclaw.resilience import ResilienceRunner, ProfileManager, AuthProfile
from picoclaw.core.message import Message

@pytest.fixture
def runner():
    profiles = [AuthProfile(api_key="test-key", provider="openai")]
    mgr = ProfileManager(profiles)
    def factory(api_key, model):
        provider = MagicMock()
        provider.chat.return_value = Message(role="assistant", content="Hello")
        return provider
    return ResilienceRunner(mgr, factory, "gpt-4o", [], max_iterations=5)

def test_runner_success(runner):
    result, messages = runner.run("openai", "system", [], [])
    assert result.content == "Hello"

def test_runner_tracks_success(runner):
    runner.run("openai", "system", [], [])
    assert runner.stats.total_successes == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_resilience_runner.py -v`
Expected: FAIL

- [ ] **Step 3: Implement runner skeleton**

```python
# picoclaw/resilience/runner.py
from typing import Callable, TYPE_CHECKING
from picoclaw.core.message import Message, ToolResult
from .classifier import FailoverReason, classify_failure, COOLDOWNS
from .profiles import ProfileManager, AuthProfile
from .stats import ResilienceStats, SimulatedFailure
from .fallback import get_fallback_chain

if TYPE_CHECKING:
    from picoclaw.providers.base import LLMProvider
    from picoclaw.tools.base import Tool

MAX_OVERFLOW_COMPACTION = 3

class ResilienceRunner:
    def __init__(
        self,
        profile_manager: ProfileManager,
        provider_factory: Callable[[str, str], "LLMProvider"],
        model_id: str,
        fallback_models: list[str],
        max_iterations: int = 20,
    ):
        self.profile_manager = profile_manager
        self.provider_factory = provider_factory
        self.model_id = model_id
        self.fallback_models = fallback_models or get_fallback_chain(model_id)
        self.max_iterations = max_iterations
        self.stats = ResilienceStats()

    def run(
        self,
        provider_name: str,
        system: str,
        messages: list[Message],
        tools: list["Tool"],
    ) -> tuple[Message, list[Message]]:
        models_to_try = [self.model_id] + self.fallback_models
        
        for model in models_to_try:
            result = self._try_model(provider_name, model, system, messages, tools)
            if result is not None:
                if model != self.model_id:
                    self.stats.fallback_uses += 1
                return result
        
        raise RuntimeError("all profiles and fallbacks exhausted")

    def _try_model(self, provider_name, model, system, messages, tools):
        profiles = [p for p in self.profile_manager.profiles if p.provider == provider_name]
        
        for _ in range(len(profiles)):
            profile = self.profile_manager.select_profile(provider_name)
            if profile is None:
                break
            
            provider = self.provider_factory(profile.api_key, model)
            result = self._try_with_overflow_recovery(provider, profile, system, messages, tools)
            if result is not None:
                return result
        
        return None

    def _try_with_overflow_recovery(self, provider, profile, system, messages, tools):
        layer2_messages = list(messages)
        
        for compact_attempt in range(MAX_OVERFLOW_COMPACTION):
            try:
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
                    continue
                else:
                    cooldown = COOLDOWNS.get(reason, 30.0)
                    self.profile_manager.mark_failure(profile, reason, cooldown)
                    return None
        
        return None

    def _run_attempt(self, provider, system, messages, tools):
        SimulatedFailure.check_and_raise()
        
        current_messages = list(messages)
        iteration = 0
        
        while iteration < self.max_iterations:
            iteration += 1
            response = provider.chat(current_messages, tools)
            current_messages.append(response)
            
            if not response.tool_calls:
                return response, current_messages
            
            for tc in response.tool_calls:
                result = self._execute_tool(tc, tools)
                current_messages.append(Message(role="tool", content=result.content, tool_call_id=result.tool_call_id))
        
        raise RuntimeError("Tool-use loop exceeded max iterations")

    def _execute_tool(self, tc, tools):
        tools_dict = {t.name: t for t in tools}
        tool = tools_dict.get(tc.name)
        if not tool:
            return ToolResult(tc.id, f"Unknown tool: {tc.name}", is_error=True)
        try:
            result = tool.execute(**tc.arguments)
            return ToolResult(tc.id, result)
        except Exception as e:
            return ToolResult(tc.id, f"Error: {e}", is_error=True)

    def _truncate_tool_results(self, messages: list[Message]) -> list[Message]:
        result = []
        for msg in messages:
            if msg.role == "tool" and msg.content and len(msg.content) > 5000:
                truncated = Message(role=msg.role, content=msg.content[:2000] + "\n...[truncated]", tool_call_id=msg.tool_call_id)
                result.append(truncated)
            else:
                result.append(msg)
        return result

    def _compact_history(self, messages: list[Message], provider) -> list[Message]:
        if len(messages) < 6:
            return messages
        keep_count = max(4, int(len(messages) * 0.2))
        compress_count = max(2, len(messages) - keep_count)
        old_text = "\n".join(f"{m.role}: {m.content or ''}" for m in messages[:compress_count])
        summary_msg = [Message(role="user", content=f"Summarize concisely:\n{old_text}")]
        summary_resp = provider.chat(summary_msg, [])
        summary = summary_resp.content or "Unable to summarize"
        result = [Message(role="system", content=f"[Previous summary]\n{summary}")]
        result.extend(messages[compress_count:])
        return result
```

- [ ] **Step 4: Update __init__.py**

Add: `from .runner import ResilienceRunner`

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_resilience_runner.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add picoclaw/resilience/ tests/test_resilience_runner.py
git commit -m "feat(resilience): add ResilienceRunner with 3-layer retry"
```

---

## Task 6: Integrate with AgentManager

**Files:**
- Modify: `picoclaw/agents/manager.py`

- [ ] **Step 1: Update AgentManager to create ResilienceRunner**

Add imports and modify `create_agent_loop`:

```python
# Add to imports
from picoclaw.resilience import ProfileManager, AuthProfile, ResilienceRunner, get_fallback_chain

# Add to __init__
self._profile_manager: ProfileManager | None = None

# Add method
def _get_or_create_profile_manager(self) -> ProfileManager:
    if self._profile_manager is None:
        profiles = []
        if self._global_config.openai_api_key:
            profiles.append(AuthProfile(api_key=self._global_config.openai_api_key, provider="openai"))
        if self._global_config.anthropic_api_key:
            profiles.append(AuthProfile(api_key=self._global_config.anthropic_api_key, provider="anthropic"))
        self._profile_manager = ProfileManager(profiles)
    return self._profile_manager

# Add method
def create_resilience_runner(self, agent_config: AgentConfig) -> ResilienceRunner:
    provider_name = agent_config.provider or self._global_config.provider
    model = agent_config.model or self._global_config.model
    
    def provider_factory(api_key: str, model_id: str):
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
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/agents/manager.py
git commit -m "feat(agents): integrate ResilienceRunner into AgentManager"
```

---

## Task 7: Integrate with AgentLoop

**Files:**
- Modify: `picoclaw/core/loop.py`

- [ ] **Step 1: Update AgentLoop to use ResilienceRunner**

Modify `__init__` to accept optional `resilience_runner` and update `run` method:

```python
# Add to __init__ parameters
resilience_runner: "ResilienceRunner | None" = None,

# Add to self
self.resilience_runner = resilience_runner

# Modify run() method - replace direct provider.chat call
if self.resilience_runner:
    system_prompt = self.messages[0].content if self.messages and self.messages[0].role == "system" else ""
    non_system = [m for m in self.messages if m.role != "system"]
    response, updated = self.resilience_runner.run(
        provider_name=self._provider_name,
        system=system_prompt,
        messages=non_system,
        tools=list(self.tools.values()),
    )
    self.messages = ([self.messages[0]] if self.messages and self.messages[0].role == "system" else []) + updated
    return response.content or ""
else:
    # existing logic for backward compatibility
    ...
```

- [ ] **Step 2: Commit**

```bash
git add picoclaw/core/loop.py
git commit -m "feat(loop): use ResilienceRunner when available"
```

---

## Task 8: Simplify ContextGuard

**Files:**
- Modify: `picoclaw/sessions/guard.py`

- [ ] **Step 1: Remove guard_api_call, keep utilities**

Remove `guard_api_call` method. Keep `get_context_usage`, `TokenCounter`.

- [ ] **Step 2: Commit**

```bash
git add picoclaw/sessions/guard.py
git commit -m "refactor(guard): remove retry logic, keep context utilities"
```

---

## Task 9: Add Slash Commands

**Files:**
- Modify: `picoclaw/sessions/commands.py`

- [ ] **Step 1: Add resilience commands**

```python
# Add to __init__ parameters
resilience_runner=None,

# Add to self
self.resilience_runner = resilience_runner

# Add methods
def _cmd_resilience(self, args: str) -> str:
    if not self.resilience_runner:
        return "Resilience system not available."
    
    parts = args.strip().split()
    subcmd = parts[0] if parts else ""
    
    if subcmd == "cooldowns":
        status = self.resilience_runner.profile_manager.get_cooldown_status()
        lines = ["Profile cooldowns:"]
        for s in status:
            state = f"cooling ({s['remaining']:.0f}s, {s['reason']})" if s['on_cooldown'] else "ready"
            lines.append(f"  {s['provider']}: {state}")
        return "\n".join(lines)
    
    if subcmd == "fallback":
        chain = [self.resilience_runner.model_id] + self.resilience_runner.fallback_models
        return f"Fallback chain: {' → '.join(chain)}"
    
    return self.resilience_runner.stats.summary()

def _cmd_simulate_failure(self, args: str) -> str:
    from picoclaw.resilience import SimulatedFailure, FailoverReason
    reason_str = args.strip()
    try:
        reason = FailoverReason(reason_str)
        SimulatedFailure.arm(reason)
        return f"Armed simulated {reason_str} failure for next API call."
    except ValueError:
        return f"Unknown failure type: {reason_str}. Use: rate_limit, auth, timeout, overflow, billing"
```

- [ ] **Step 2: Update help text**

Add to `_cmd_help`:
```
  /resilience         - Show resilience stats
  /resilience cooldowns - Show profile cooldown status
  /resilience fallback  - Show fallback model chain
  /simulate-failure <type> - Arm failure (rate_limit, auth, timeout, overflow)
```

- [ ] **Step 3: Commit**

```bash
git add picoclaw/sessions/commands.py
git commit -m "feat(commands): add /resilience and /simulate-failure"
```

---

## Task 10: Wire Up in CLI

**Files:**
- Modify: `picoclaw/cli/main.py`

- [ ] **Step 1: Pass resilience_runner to command handler factory**

Update `command_handler_factory` to include `resilience_runner` parameter.

- [ ] **Step 2: Commit**

```bash
git add picoclaw/cli/main.py
git commit -m "feat(cli): wire up resilience system"
```

---

## Task 11: Final Integration Test

- [ ] **Step 1: Run all tests**

Run: `pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Manual E2E test**

```bash
picoclaw
# Test /resilience command
# Test /simulate-failure rate_limit then send message
# Verify retry behavior in logs
```

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat(resilience): complete resilience system implementation"
```
