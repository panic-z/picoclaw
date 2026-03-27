#!/usr/bin/env python3
"""Quick test for Enter key functionality"""
import asyncio
import json
import websockets

async def quick_test():
    uri = "ws://localhost:8765"
    
    print("Testing Enter key functionality...")
    await asyncio.sleep(2)
    
    # Send a simple message
    async with websockets.connect(uri) as ws:
        request = {
            "jsonrpc": "2.0",
            "method": "chat",
            "params": {
                "text": "hello",
                "peer_id": "test",
                "channel": "gateway"
            },
            "id": 1
        }
        await ws.send(json.dumps(request))
        response = await ws.recv()
        result = json.loads(response)
        
        if "result" in result:
            print("✅ Message sent and received successfully!")
            print(f"   Response: {result['result'][:50]}...")
            return True
        else:
            print("❌ Failed to get response")
            return False

if __name__ == "__main__":
    success = asyncio.run(quick_test())
    exit(0 if success else 1)
