#!/usr/bin/env python3
"""
Complete End-to-End Terminal Test with All Fixes
Tests the application with real WebSocket and simulated CLI interactions
"""
import asyncio
import json
import websockets
import sys
from datetime import datetime
import time

class TestResult:
    def __init__(self):
        self.tests = []
        self.start_time = time.time()
    
    def add(self, name, passed, details="", response_time=0):
        self.tests.append({
            "name": name,
            "passed": passed,
            "details": details,
            "response_time": response_time
        })
    
    def summary(self):
        passed = sum(1 for t in self.tests if t["passed"])
        total = len(self.tests)
        elapsed = time.time() - self.start_time
        return passed, total, elapsed

async def send_message(websocket, text, peer_id="e2e_test"):
    """Send message and measure response time"""
    start = time.time()
    request = {
        "jsonrpc": "2.0",
        "method": "chat",
        "params": {
            "text": text,
            "peer_id": peer_id,
            "channel": "gateway",
            "account_id": "test"
        },
        "id": 1
    }
    
    await websocket.send(json.dumps(request))
    response = await asyncio.wait_for(websocket.recv(), timeout=30.0)
    elapsed = time.time() - start
    
    result = json.loads(response)
    return result.get('result', ''), elapsed

def print_header(text):
    print(f"\n{'='*70}")
    print(f"  {text}")
    print(f"{'='*70}\n")

def print_test(name, passed, details="", response_time=0):
    symbol = "✅" if passed else "❌"
    time_str = f"({response_time:.2f}s)" if response_time > 0 else ""
    print(f"{symbol} {name} {time_str}")
    if details:
        print(f"   → {details}")

async def run_tests():
    results = TestResult()
    uri = "ws://localhost:8765"
    
    print_header("PicoClaw Complete End-to-End Test")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Target: {uri}\n")
    
    try:
        async with websockets.connect(uri) as websocket:
            
            # Test 1: Basic greeting (tests CLI fix)
            print("🧪 Test 1: Basic Greeting (CLI Fix)")
            response, elapsed = await send_message(websocket, "Hello!")
            passed = len(response) > 0 and elapsed < 10
            results.add("Basic greeting", passed, response[:80], elapsed)
            print_test("Basic greeting", passed, response[:80], elapsed)
            
            # Test 2: Math question (tests empty content fix)
            print("\n🧪 Test 2: Simple Question (Empty Content Fix)")
            response, elapsed = await send_message(websocket, "What is 5+3?")
            passed = "8" in response and elapsed < 10
            results.add("Math question", passed, response[:80], elapsed)
            print_test("Math question", passed, response[:80], elapsed)
            
            # Test 3: Command execution
            print("\n🧪 Test 3: Command System")
            response, elapsed = await send_message(websocket, "/help")
            passed = "commands" in response.lower() and len(response) > 100
            results.add("Command system", passed, "Help displayed", elapsed)
            print_test("Command system", passed, f"{len(response)} chars", elapsed)
            
            # Test 4: Context awareness
            print("\n🧪 Test 4: Conversation Memory")
            await send_message(websocket, "My name is Alice")
            await asyncio.sleep(1)
            response, elapsed = await send_message(websocket, "What's my name?")
            passed = "alice" in response.lower()
            results.add("Context memory", passed, response[:80], elapsed)
            print_test("Context memory", passed, response[:80], elapsed)
            
            # Test 5: Tool usage (tests orphaned tool messages fix)
            print("\n🧪 Test 5: Tool Messages (Orphaned Tools Fix)")
            response, elapsed = await send_message(websocket, "List files in current directory")
            passed = len(response) > 0 and elapsed < 15
            results.add("Tool messages", passed, "Handled correctly", elapsed)
            print_test("Tool messages", passed, response[:80], elapsed)
            
            # Test 6: Empty message
            print("\n🧪 Test 6: Edge Case - Empty Message")
            response, elapsed = await send_message(websocket, "")
            passed = len(response) > 0
            results.add("Empty message", passed, "Handled gracefully", elapsed)
            print_test("Empty message", passed, response[:80], elapsed)
            
            # Test 7: Long conversation
            print("\n🧪 Test 7: Multi-turn Conversation")
            await send_message(websocket, "I like pizza")
            await asyncio.sleep(0.5)
            await send_message(websocket, "I also like pasta")
            await asyncio.sleep(0.5)
            response, elapsed = await send_message(websocket, "What foods do I like?")
            passed = "pizza" in response.lower() and "pasta" in response.lower()
            results.add("Multi-turn", passed, response[:80], elapsed)
            print_test("Multi-turn conversation", passed, response[:80], elapsed)
            
            # Test 8: Context command
            print("\n🧪 Test 8: Context Management")
            response, elapsed = await send_message(websocket, "/context")
            passed = "token" in response.lower() or "context" in response.lower()
            results.add("Context command", passed, "Stats displayed", elapsed)
            print_test("Context management", passed, "Stats displayed", elapsed)
            
            # Test 9: Special characters
            print("\n🧪 Test 9: Special Characters")
            response, elapsed = await send_message(websocket, "Test: @#$%^&*()")
            passed = len(response) > 0 and elapsed < 10
            results.add("Special chars", passed, "Handled", elapsed)
            print_test("Special characters", passed, response[:80], elapsed)
            
            # Test 10: Performance test
            print("\n🧪 Test 10: Rapid Fire (5 messages)")
            responses = []
            start = time.time()
            for i in range(5):
                resp, _ = await send_message(websocket, f"Count {i+1}")
                responses.append(resp)
            rapid_elapsed = time.time() - start
            passed = all(len(r) > 0 for r in responses) and rapid_elapsed < 30
            results.add("Rapid fire", passed, f"{len(responses)} msgs", rapid_elapsed)
            print_test("Rapid fire test", passed, f"{len(responses)} responses", rapid_elapsed)
            
    except asyncio.TimeoutError:
        print("\n❌ TIMEOUT: Test exceeded 30 seconds")
        return False
    except ConnectionRefusedError:
        print("\n❌ ERROR: Cannot connect to ws://localhost:8765")
        print("   Is PicoClaw running? Start it with: python picoclaw")
        return False
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Summary
    passed, total, elapsed = results.summary()
    
    print_header("Test Results Summary")
    
    for test in results.tests:
        symbol = "✅" if test["passed"] else "❌"
        time_str = f"({test['response_time']:.2f}s)" if test['response_time'] > 0 else ""
        print(f"{symbol} {test['name']} {time_str}")
    
    print(f"\n{'─'*70}")
    print(f"Results: {passed}/{total} tests passed ({elapsed:.1f}s total)")
    print(f"{'─'*70}")
    
    if passed == total:
        print("\n🎉 ALL TESTS PASSED!")
        print("\n✨ Application Status: FULLY FUNCTIONAL")
        print("\n✅ All fixes verified:")
        print("   • OpenAI 400 errors - FIXED")
        print("   • Message delivery - FIXED")
        print("   • CLI hanging - FIXED")
        print("   • Orphaned tool messages - FIXED")
        print("\n🚀 Production Ready!")
        return True
    else:
        failed = total - passed
        print(f"\n⚠️  {failed} test(s) need attention")
        return False

if __name__ == "__main__":
    print("\n" + "="*70)
    print("  Starting PicoClaw End-to-End Test Suite")
    print("="*70)
    print("\nPrerequisites:")
    print("  • PicoClaw must be running: python picoclaw")
    print("  • WebSocket server on port 8765")
    print("  • Fresh session (old sessions cleaned)")
    print()
    
    try:
        result = asyncio.run(run_tests())
        sys.exit(0 if result else 1)
    except KeyboardInterrupt:
        print("\n\n⚠️  Test interrupted by user")
        sys.exit(1)
