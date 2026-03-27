#!/usr/bin/env python3
"""Test background message queuing during input"""
import asyncio
import json
import time
import websockets

async def test_background_messages():
    """Test that background messages don't interfere with input prompt"""
    uri = "ws://localhost:8765"
    
    print("Waiting 5 seconds for app to stabilize...")
    await asyncio.sleep(5)
    
    print("\n=== Test 1: Send message during input wait ===")
    async with websockets.connect(uri) as ws:
        request = {
            "jsonrpc": "2.0",
            "method": "chat",
            "params": {
                "text": "Hello",
                "peer_id": "test",
                "channel": "gateway"
            },
            "id": 1
        }
        await ws.send(json.dumps(request))
        response = await ws.recv()
        result = json.loads(response)
        print(f"Response: {result.get('result', '')[:50]}")
    
    print("\n=== Test 2: Wait for heartbeat (should not disrupt prompt) ===")
    print("Waiting 65 seconds for heartbeat...")
    await asyncio.sleep(65)
    
    print("\n=== Test 3: Send another message after heartbeat ===")
    async with websockets.connect(uri) as ws:
        request = {
            "jsonrpc": "2.0",
            "method": "chat",
            "params": {
                "text": "After heartbeat",
                "peer_id": "test",
                "channel": "gateway"
            },
            "id": 2
        }
        await ws.send(json.dumps(request))
        response = await ws.recv()
        result = json.loads(response)
        print(f"Response: {result.get('result', '')[:50]}")
    
    print("\n✅ Test complete - check terminal output for clean display")

if __name__ == "__main__":
    asyncio.run(test_background_messages())
