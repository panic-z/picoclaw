#!/usr/bin/env python3
"""Interactive test for terminal output - simulates user typing"""
import asyncio
import json
import time
import websockets

async def simulate_user_interaction():
    """Simulate a real user typing messages"""
    uri = "ws://localhost:8765"
    
    print("=== Terminal Output Test ===\n")
    print("This test simulates a user typing messages to verify:")
    print("1. Prompts appear cleanly")
    print("2. Responses don't duplicate")
    print("3. Background messages don't interfere\n")
    
    await asyncio.sleep(3)  # Wait for app to start
    
    messages = [
        ("Hello", "Test greeting"),
        ("What can you do?", "Test capabilities question"),
        ("Tell me a joke", "Test creative response"),
        ("Thanks", "Test acknowledgment"),
    ]
    
    for i, (text, description) in enumerate(messages, 1):
        print(f"\n[{i}/4] {description}: '{text}'")
        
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
            response = await ws.recv()
            result = json.loads(response)
            
            reply = result.get('result', '')
            print(f"   Response: {reply[:60]}{'...' if len(reply) > 60 else ''}")
        
        await asyncio.sleep(2)  # Pause between messages
    
    print("\n✅ Test complete!")
    print("\nNow check your terminal running 'python picoclaw' - the output should be:")
    print("- Each 'You:' prompt on its own line")
    print("- Each 'Assistant:' response clearly separated")
    print("- No duplicate text")
    print("- Clean formatting")

if __name__ == "__main__":
    asyncio.run(simulate_user_interaction())
