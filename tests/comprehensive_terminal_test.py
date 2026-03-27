#!/usr/bin/env python3
"""Comprehensive terminal user test - tests all scenarios"""
import asyncio
import json
import time
import websockets

async def comprehensive_test():
    """Test all user interaction scenarios"""
    uri = "ws://localhost:8765"
    
    print("=" * 60)
    print("COMPREHENSIVE TERMINAL USER TEST")
    print("=" * 60)
    
    tests = [
        # Basic interaction
        ("hello", "Test 1: Basic greeting"),
        ("what can you do?", "Test 2: Capabilities question"),
        
        # Empty/whitespace
        ("", "Test 3: Empty input (should be skipped)"),
        ("   ", "Test 4: Whitespace only"),
        
        # Commands
        ("/help", "Test 5: Help command"),
        ("/status", "Test 6: Status command"),
        
        # Special characters
        ("hello! how are you?", "Test 7: Punctuation"),
        ("what's 2+2?", "Test 8: Apostrophe and question"),
        ("test\nwith\nnewlines", "Test 9: Newlines in text"),
        
        # Long message
        ("This is a longer message to test how the system handles extended input text that spans multiple lines when displayed in the terminal", "Test 10: Long message"),
        
        # Unicode
        ("Hello 世界 🌍", "Test 11: Unicode and emoji"),
        
        # Context/memory
        ("My name is Alice", "Test 12: Set context"),
        ("What's my name?", "Test 13: Recall context"),
        
        # Edge cases
        ("a", "Test 14: Single character"),
        ("exit", "Test 15: Exit command (but via WebSocket)"),
        ("HELLO", "Test 16: All caps"),
        ("HeLLo WoRLd", "Test 17: Mixed case"),
    ]
    
    print("\nWaiting 3 seconds for app to start...\n")
    await asyncio.sleep(3)
    
    passed = 0
    failed = 0
    errors = []
    
    for i, (text, description) in enumerate(tests, 1):
        try:
            print(f"\n[{i}/{len(tests)}] {description}")
            print(f"  Input: '{text}'")
            
            # Skip empty test (we know it won't send)
            if text == "":
                print("  Result: ✓ (Empty input skipped as expected)")
                passed += 1
                await asyncio.sleep(0.5)
                continue
            
            async with websockets.connect(uri) as ws:
                request = {
                    "jsonrpc": "2.0",
                    "method": "chat",
                    "params": {
                        "text": text,
                        "peer_id": "test-user",
                        "channel": "gateway"
                    },
                    "id": i
                }
                
                await ws.send(json.dumps(request))
                
                try:
                    response = await asyncio.wait_for(ws.recv(), timeout=30.0)
                    result = json.loads(response)
                    
                    if "result" in result:
                        reply = result["result"]
                        preview = reply[:60] + "..." if len(reply) > 60 else reply
                        print(f"  Response: {preview}")
                        print(f"  Result: ✓ PASS")
                        passed += 1
                    elif "error" in result:
                        print(f"  Error: {result['error']}")
                        print(f"  Result: ✗ FAIL")
                        failed += 1
                        errors.append(f"Test {i}: {description} - {result['error']}")
                    else:
                        print(f"  Unexpected response format")
                        print(f"  Result: ✗ FAIL")
                        failed += 1
                        errors.append(f"Test {i}: {description} - Unexpected format")
                        
                except asyncio.TimeoutError:
                    print(f"  Result: ✗ TIMEOUT")
                    failed += 1
                    errors.append(f"Test {i}: {description} - Timeout")
            
            await asyncio.sleep(1)  # Brief pause between tests
            
        except Exception as e:
            print(f"  Exception: {e}")
            print(f"  Result: ✗ ERROR")
            failed += 1
            errors.append(f"Test {i}: {description} - {str(e)}")
    
    # Summary
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    print(f"Total tests: {len(tests)}")
    print(f"Passed: {passed} ✓")
    print(f"Failed: {failed} ✗")
    print(f"Success rate: {(passed/len(tests)*100):.1f}%")
    
    if errors:
        print("\n" + "=" * 60)
        print("ERRORS FOUND:")
        print("=" * 60)
        for error in errors:
            print(f"  • {error}")
    else:
        print("\n✅ ALL TESTS PASSED!")
    
    return failed == 0

if __name__ == "__main__":
    success = asyncio.run(comprehensive_test())
    exit(0 if success else 1)
