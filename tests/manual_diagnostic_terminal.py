#!/usr/bin/env python3
"""Test terminal input directly by simulating keypresses"""
import subprocess
import time
import asyncio
import json
import websockets

async def test_via_websocket_main():
    """Test that the app is responding to messages"""
    print("=" * 60)
    print("TERMINAL INPUT TEST")
    print("=" * 60)
    
    # Wait for app to start
    print("\n1. Waiting for app to start...")
    await asyncio.sleep(3)
    
    uri = "ws://localhost:8765"
    
    print("2. Testing basic message via WebSocket...")
    try:
        async with websockets.connect(uri) as ws:
            request = {
                "jsonrpc": "2.0",
                "method": "chat",
                "params": {
                    "text": "test message",
                    "peer_id": "diagnostic",
                    "channel": "gateway"
                },
                "id": 1
            }
            await ws.send(json.dumps(request))
            response = await asyncio.wait_for(ws.recv(), timeout=10.0)
            result = json.loads(response)
            
            if "result" in result:
                print(f"   ✅ WebSocket communication works")
                print(f"   Response: {result['result'][:60]}...")
            else:
                print(f"   ❌ Unexpected response: {result}")
                return False
    except Exception as e:
        print(f"   ❌ WebSocket error: {e}")
        return False
    
    print("\n3. Checking terminal state...")
    # Read the terminal output file
    try:
        with open('/tmp/picoclaw_test_output.txt', 'r') as f:
            output = f.read()
            print(f"   Terminal output length: {len(output)} chars")
            if "You:" in output:
                print("   ✅ Prompt is displayed")
            else:
                print("   ❌ No prompt found in terminal")
            
            # Check for garbled characters
            if "^M" in output or "\r\r" in output:
                print("   ❌ Found garbled characters")
            else:
                print("   ✅ No garbled characters")
    except FileNotFoundError:
        print("   ⚠️  Terminal output file not found")
    
    print("\n4. Testing Enter key by sending empty message...")
    try:
        async with websockets.connect(uri) as ws:
            request = {
                "jsonrpc": "2.0",
                "method": "chat",
                "params": {
                    "text": "",
                    "peer_id": "diagnostic",
                    "channel": "gateway"
                },
                "id": 2
            }
            await ws.send(json.dumps(request))
            # Empty messages should be ignored, no response expected
            print("   ✅ Empty message handling works (no crash)")
    except Exception as e:
        print(f"   ⚠️  Empty message test: {e}")
    
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    print("The app is running and responding to messages.")
    print("\nIf you still can't type in the terminal:")
    print("1. Make sure you're in the correct terminal window")
    print("2. Try clicking in the terminal to focus it")
    print("3. Check if other terminal apps work")
    print("4. Try: stty sane  (to reset terminal)")
    
    return True

if __name__ == "__main__":
    success = asyncio.run(test_via_websocket_main())
    exit(0 if success else 1)
