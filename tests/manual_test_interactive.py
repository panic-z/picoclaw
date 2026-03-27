#!/usr/bin/env python3
"""
Interactive terminal test - shows actual conversation
"""
import asyncio
import json
import websockets
from datetime import datetime

async def chat_session():
    uri = "ws://localhost:8765"
    
    print("\n" + "="*60)
    print("PicoClaw Interactive Test Session")
    print("="*60)
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    conversations = [
        ("Hi there!", "1. Basic greeting"),
        ("What is 2+2?", "2. Simple math"),
        ("Tell me a joke", "3. Creative request"),
        ("/help", "4. Command test"),
        ("My favorite color is blue", "5. Setting context"),
        ("What's my favorite color?", "6. Recall test"),
    ]
    
    try:
        async with websockets.connect(uri) as websocket:
            for user_msg, test_name in conversations:
                print(f"\n{'─'*60}")
                print(f"Test: {test_name}")
                print(f"{'─'*60}")
                print(f"You: {user_msg}")
                
                request = {
                    "jsonrpc": "2.0",
                    "method": "chat",
                    "params": {
                        "text": user_msg,
                        "peer_id": "interactive_test",
                        "channel": "gateway",
                        "account_id": "test"
                    },
                    "id": 1
                }
                
                await websocket.send(json.dumps(request))
                response = await asyncio.wait_for(websocket.recv(), timeout=30.0)
                result = json.loads(response)
                
                assistant_msg = result.get('result', '')
                print(f"Assistant: {assistant_msg}\n")
                
                await asyncio.sleep(1)
                
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(chat_session())
