#!/usr/bin/env python3
"""
Complete terminal user test - simulates real user interactions
Tests all major features of PicoClaw
"""
import asyncio
import json
import websockets
import sys
from datetime import datetime

class Colors:
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    END = '\033[0m'
    BOLD = '\033[1m'

async def send_message(websocket, text, peer_id="test_user"):
    """Send a message and get response"""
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
    result = json.loads(response)
    return result.get('result', '')

def print_test(name, status, details=""):
    """Print test result"""
    symbol = f"{Colors.GREEN}✓{Colors.END}" if status else f"{Colors.RED}✗{Colors.END}"
    print(f"{symbol} {Colors.BOLD}{name}{Colors.END}")
    if details:
        print(f"  {Colors.CYAN}{details}{Colors.END}")

async def test_complete_session():
    uri = "ws://localhost:8765"
    test_results = []
    
    print(f"\n{Colors.BOLD}{'='*60}{Colors.END}")
    print(f"{Colors.BOLD}PicoClaw Complete User Test{Colors.END}")
    print(f"{Colors.BOLD}{'='*60}{Colors.END}\n")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    try:
        async with websockets.connect(uri) as websocket:
            
            # Test 1: Basic greeting
            print(f"{Colors.YELLOW}Test 1: Basic Chat{Colors.END}")
            response = await send_message(websocket, "hi")
            success = len(response) > 0 and ("hi" in response.lower() or "hello" in response.lower())
            print_test("Basic greeting", success, f"Response: {response[:100]}...")
            test_results.append(("Basic greeting", success))
            await asyncio.sleep(1)
            
            # Test 2: Simple question
            print(f"\n{Colors.YELLOW}Test 2: Question Answering{Colors.END}")
            response = await send_message(websocket, "What is 2+2?")
            success = "4" in response
            print_test("Math question", success, f"Response: {response[:100]}...")
            test_results.append(("Math question", success))
            await asyncio.sleep(1)
            
            # Test 3: Help command
            print(f"\n{Colors.YELLOW}Test 3: Command System{Colors.END}")
            response = await send_message(websocket, "/help")
            success = "commands" in response.lower() or "help" in response.lower()
            print_test("/help command", success, "Command list displayed")
            test_results.append(("/help command", success))
            await asyncio.sleep(1)
            
            # Test 4: Context command
            print(f"\n{Colors.YELLOW}Test 4: Context Management{Colors.END}")
            response = await send_message(websocket, "/context")
            success = "token" in response.lower() or "context" in response.lower()
            print_test("/context command", success, "Context info displayed")
            test_results.append(("/context command", success))
            await asyncio.sleep(1)
            
            # Test 5: List agents
            print(f"\n{Colors.YELLOW}Test 5: Agent Management{Colors.END}")
            response = await send_message(websocket, "/agents")
            success = "default" in response.lower() or "agent" in response.lower()
            print_test("/agents command", success, "Agents listed")
            test_results.append(("/agents command", success))
            await asyncio.sleep(1)
            
            # Test 6: Conversation continuity
            print(f"\n{Colors.YELLOW}Test 6: Conversation Memory{Colors.END}")
            await send_message(websocket, "Remember this number: 42")
            await asyncio.sleep(1)
            response = await send_message(websocket, "What number did I just tell you?")
            success = "42" in response
            print_test("Conversation memory", success, f"Remembered: {success}")
            test_results.append(("Conversation memory", success))
            await asyncio.sleep(1)
            
            # Test 7: Complex request
            print(f"\n{Colors.YELLOW}Test 7: Complex Instructions{Colors.END}")
            response = await send_message(websocket, "List 3 programming languages")
            success = len(response) > 50  # Should be a substantial response
            print_test("Complex request", success, f"Response length: {len(response)} chars")
            test_results.append(("Complex request", success))
            await asyncio.sleep(1)
            
            # Test 8: Empty message handling
            print(f"\n{Colors.YELLOW}Test 8: Edge Cases{Colors.END}")
            response = await send_message(websocket, "")
            success = len(response) > 0  # Should handle gracefully
            print_test("Empty message handling", success, "Handled gracefully")
            test_results.append(("Empty message", success))
            await asyncio.sleep(1)
            
            # Test 9: Special characters
            print(f"\n{Colors.YELLOW}Test 9: Special Characters{Colors.END}")
            response = await send_message(websocket, "Echo: @#$%^&*()")
            success = len(response) > 0
            print_test("Special characters", success, "Handled correctly")
            test_results.append(("Special characters", success))
            await asyncio.sleep(1)
            
            # Test 10: Long message
            print(f"\n{Colors.YELLOW}Test 10: Long Messages{Colors.END}")
            long_msg = "Tell me about " + "artificial intelligence " * 20
            response = await send_message(websocket, long_msg)
            success = len(response) > 0
            print_test("Long message", success, f"Response: {len(response)} chars")
            test_results.append(("Long message", success))
            
    except asyncio.TimeoutError:
        print(f"{Colors.RED}✗ TIMEOUT: Response took too long{Colors.END}")
        return False
    except Exception as e:
        print(f"{Colors.RED}✗ Error: {e}{Colors.END}")
        import traceback
        traceback.print_exc()
        return False
    
    # Summary
    print(f"\n{Colors.BOLD}{'='*60}{Colors.END}")
    print(f"{Colors.BOLD}Test Summary{Colors.END}")
    print(f"{Colors.BOLD}{'='*60}{Colors.END}\n")
    
    passed = sum(1 for _, success in test_results if success)
    total = len(test_results)
    
    for name, success in test_results:
        symbol = f"{Colors.GREEN}✓{Colors.END}" if success else f"{Colors.RED}✗{Colors.END}"
        print(f"{symbol} {name}")
    
    print(f"\n{Colors.BOLD}Results: {passed}/{total} tests passed{Colors.END}")
    
    if passed == total:
        print(f"{Colors.GREEN}{Colors.BOLD}🎉 All tests passed! Application is fully functional.{Colors.END}\n")
        return True
    else:
        print(f"{Colors.YELLOW}⚠️  {total - passed} test(s) need attention{Colors.END}\n")
        return False

if __name__ == "__main__":
    try:
        result = asyncio.run(test_complete_session())
        sys.exit(0 if result else 1)
    except KeyboardInterrupt:
        print(f"\n{Colors.YELLOW}Test interrupted by user{Colors.END}")
        sys.exit(1)
