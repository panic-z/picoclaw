#!/usr/bin/env python3
"""Test error handling and edge cases"""
import asyncio
import json
import websockets

async def error_handling_test():
    """Test error scenarios"""
    uri = "ws://localhost:8765"
    
    print("=" * 60)
    print("ERROR HANDLING & EDGE CASE TESTS")
    print("=" * 60)
    
    tests = [
        # Very long message
        ("x" * 10000, "Test 1: Very long message (10k chars)"),
        
        # Special characters
        ("<script>alert('xss')</script>", "Test 2: XSS attempt"),
        ("'; DROP TABLE users; --", "Test 3: SQL injection attempt"),
        ("../../etc/passwd", "Test 4: Path traversal attempt"),
        
        # Rapid fire
        ("rapid1", "Test 5a: Rapid fire message 1"),
        ("rapid2", "Test 5b: Rapid fire message 2"),
        ("rapid3", "Test 5c: Rapid fire message 3"),
        
        # Binary/control characters
        ("hello\x00world", "Test 6: Null byte"),
        ("test\ttest", "Test 7: Tab character"),
        ("line1\r\nline2", "Test 8: CRLF"),
        
        # Unicode edge cases
        ("🔥" * 100, "Test 9: 100 emojis"),
        ("𝓗𝓮𝓵𝓵𝓸", "Test 10: Math alphanumeric"),
        
        # JSON special chars
        ('{"test": "value"}', "Test 11: JSON in message"),
        ('"quoted"', "Test 12: Quoted text"),
        ("back\\slash", "Test 13: Backslash"),
    ]
    
    print("\nRunning edge case tests...\n")
    
    passed = 0
    failed = 0
    errors = []
    
    for i, (text, description) in enumerate(tests, 1):
        try:
            print(f"[{i}/{len(tests)}] {description}")
            preview = text[:40] + "..." if len(text) > 40 else text
            print(f"  Input: '{preview}'")
            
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
                    
                    if "result" in result or "error" in result:
                        print(f"  Result: ✓ PASS (handled correctly)")
                        passed += 1
                    else:
                        print(f"  Result: ✗ FAIL (unexpected format)")
                        failed += 1
                        errors.append(f"{description} - Unexpected format")
                        
                except asyncio.TimeoutError:
                    print(f"  Result: ✗ TIMEOUT")
                    failed += 1
                    errors.append(f"{description} - Timeout")
            
            # Brief pause except for rapid fire tests
            if "rapid" not in description.lower():
                await asyncio.sleep(0.5)
            
        except Exception as e:
            print(f"  Exception: {e}")
            print(f"  Result: ✗ ERROR")
            failed += 1
            errors.append(f"{description} - {str(e)}")
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Passed: {passed} ✓")
    print(f"Failed: {failed} ✗")
    
    if errors:
        print("\nErrors:")
        for error in errors:
            print(f"  • {error}")
    else:
        print("\n✅ ALL EDGE CASE TESTS PASSED!")
    
    return failed == 0

if __name__ == "__main__":
    success = asyncio.run(error_handling_test())
    exit(0 if success else 1)
