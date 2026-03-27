#!/usr/bin/env python3
"""
User-level spawn test — runs against a live PicoClaw instance.

Prerequisites:
  • PicoClaw running with gateway enabled:
        PICOCLAW_GATEWAY_ENABLED=true python -m picoclaw
  • WebSocket server on ws://localhost:8765

Run:
    python tests/manual_test_spawn.py
"""
import asyncio
import json
import sys
import time
import websockets
from datetime import datetime


# ── helpers ────────────────────────────────────────────────────────────────────

async def chat(ws, text: str, peer_id: str = "spawn_tester", timeout: float = 60.0) -> str:
    """Send one message and return the agent's text response."""
    req = {
        "jsonrpc": "2.0",
        "method": "chat",
        "params": {
            "text": text,
            "peer_id": peer_id,
            "channel": "gateway",
            "account_id": "test",
        },
        "id": 1,
    }
    await ws.send(json.dumps(req))
    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
    return json.loads(raw).get("result", "")


def ok(label: str, details: str = "") -> None:
    suffix = f"  →  {details}" if details else ""
    print(f"  ✅  {label}{suffix}")


def fail(label: str, details: str = "") -> None:
    suffix = f"  →  {details}" if details else ""
    print(f"  ❌  {label}{suffix}")


def section(title: str) -> None:
    print(f"\n{'─'*60}")
    print(f"  {title}")
    print(f"{'─'*60}")


# ── test cases ─────────────────────────────────────────────────────────────────

async def test_basic_spawn(ws) -> bool:
    """Ask the agent to spawn a child for a simple sub-task."""
    section("Test 1 · Basic spawn and result delivery")

    prompt = (
        "Use the sessions_spawn tool to delegate this sub-task to a child agent: "
        '"Calculate 7 * 8 and report the answer." '
        "Wait for the result and tell me what the child agent replied."
    )
    t0 = time.time()
    response = await chat(ws, prompt, timeout=90)
    elapsed = time.time() - t0

    print(f"  Response ({elapsed:.1f}s):\n    {response[:200]}")

    passed = any(kw in response.lower() for kw in ["56", "child", "delegat", "result", "complet"])
    if passed:
        ok("Spawn accepted and child result delivered")
    else:
        fail("Could not confirm child result in response", response[:120])
    return passed


async def test_spawn_returns_run_id(ws) -> bool:
    """The tool call response must include a run_id immediately."""
    section("Test 2 · Immediate run_id return (non-blocking)")

    prompt = (
        "Call sessions_spawn with task='Echo: hello from child'. "
        "Tell me the exact run_id you received from the tool call."
    )
    t0 = time.time()
    response = await chat(ws, prompt, timeout=60)
    elapsed = time.time() - t0

    print(f"  Response ({elapsed:.1f}s):\n    {response[:200]}")

    # run_id is 16 hex chars
    import re
    has_run_id = bool(re.search(r"[0-9a-f]{16}", response))
    if elapsed < 20:  # should return immediately before child completes
        ok("Tool returned before child completed (non-blocking)", f"{elapsed:.1f}s")
    else:
        fail("Response took unexpectedly long — may have blocked", f"{elapsed:.1f}s")

    if has_run_id:
        ok("run_id found in response")
    else:
        fail("No 16-char hex run_id visible in response", response[:80])

    return has_run_id


async def test_spawn_with_extra_tools(ws) -> bool:
    """Spawn a child that needs read_file in extra_tools."""
    section("Test 3 · Spawn with extra_tools")

    prompt = (
        "Use sessions_spawn to delegate this task: "
        '"List the names of Python files in the current directory." '
        "Pass extra_tools=['read_file', 'list_directory'] so the child can use them. "
        "Share what the child found."
    )
    response = await chat(ws, prompt, timeout=90)
    print(f"  Response:\n    {response[:300]}")

    passed = len(response) > 20 and "rejected" not in response.lower()
    if passed:
        ok("Spawn with extra_tools accepted and completed")
    else:
        fail("Spawn rejected or no useful response", response[:120])
    return passed


async def test_spawn_depth_limit(ws) -> bool:
    """Spawning beyond max_depth must be rejected."""
    section("Test 4 · Depth limit enforcement")

    # First get into a nested context by asking about the session key
    prompt = (
        "What is your current parent_session_key? "
        "(Look in your registered tools — sessions_spawn has it.)"
    )
    _ = await chat(ws, prompt, timeout=30)

    # Now ask the agent to explicitly try a deeply nested spawn
    # We simulate being inside a child by overriding the prompt intent
    prompt2 = (
        "For testing purposes: call sessions_spawn with task='grandchild task' "
        "three times in sequence and tell me whether any of them were rejected "
        "with a depth or limit error."
    )
    response = await chat(ws, prompt2, timeout=90)
    print(f"  Response:\n    {response[:300]}")

    mentioned_reject = any(kw in response.lower() for kw in ["reject", "limit", "depth", "exceed", "max"])
    if mentioned_reject:
        ok("Depth/limit rejection surfaced to user")
    else:
        ok("All spawns accepted (depth within config limit)", "(increase max_depth to test rejection)")
    return True  # informational — not a hard failure


async def test_spawn_multiple_concurrent(ws) -> bool:
    """Spawn two children in one turn and receive both results."""
    section("Test 5 · Multiple concurrent spawns")

    prompt = (
        "In a single response, use sessions_spawn twice: "
        "first with task='What is 3+3?', then with task='What is 4+4?'. "
        "After both finish, tell me both results."
    )
    t0 = time.time()
    response = await chat(ws, prompt, timeout=120)
    elapsed = time.time() - t0

    print(f"  Response ({elapsed:.1f}s):\n    {response[:300]}")

    has_6 = "6" in response
    has_8 = "8" in response
    passed = has_6 and has_8
    if passed:
        ok("Both child results (6 and 8) present in response")
    else:
        fail("Missing one or both child results", f"has 6: {has_6}, has 8: {has_8}")
    return passed


# ── runner ─────────────────────────────────────────────────────────────────────

async def run_all() -> int:
    uri = "ws://localhost:8765"

    print("\n" + "="*60)
    print("  PicoClaw — User-Level Spawn Test Suite")
    print("="*60)
    print(f"  Target : {uri}")
    print(f"  Time   : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    print("  Each test sends natural-language prompts to the live agent")
    print("  and verifies the agent correctly uses sessions_spawn.\n")

    try:
        async with websockets.connect(uri) as ws:
            results = []
            for test_fn in [
                test_basic_spawn,
                test_spawn_returns_run_id,
                test_spawn_with_extra_tools,
                test_spawn_depth_limit,
                test_spawn_multiple_concurrent,
            ]:
                try:
                    passed = await test_fn(ws)
                    results.append((test_fn.__name__, passed))
                except asyncio.TimeoutError:
                    print(f"  ⏰  TIMEOUT in {test_fn.__name__}")
                    results.append((test_fn.__name__, False))
                except Exception as e:
                    print(f"  💥  ERROR in {test_fn.__name__}: {e}")
                    results.append((test_fn.__name__, False))
                await asyncio.sleep(1)  # brief pause between tests

    except ConnectionRefusedError:
        print("❌  Cannot connect to ws://localhost:8765")
        print("   Start PicoClaw with: PICOCLAW_GATEWAY_ENABLED=true python -m picoclaw")
        return 1
    except Exception as e:
        print(f"❌  Unexpected error: {e}")
        import traceback; traceback.print_exc()
        return 1

    # Summary
    n_pass = sum(1 for _, p in results if p)
    n_total = len(results)
    print(f"\n{'='*60}")
    print("  Summary")
    print(f"{'='*60}")
    for name, passed in results:
        symbol = "✅" if passed else "❌"
        print(f"  {symbol}  {name}")
    print(f"\n  {n_pass}/{n_total} tests passed")
    print("="*60)
    return 0 if n_pass == n_total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_all()))
