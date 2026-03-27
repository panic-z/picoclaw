#!/usr/bin/env python3
"""
End-to-end API test for OpenAI provider fix.
Tests the 400 Bad Request bug fix with real API calls.
"""
import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

# Load .env file
from dotenv import load_dotenv
load_dotenv()

# Import after path is set
from picoclaw.core.message import Message, ToolCall
from picoclaw.tools.base import SafetyLevel
from picoclaw.providers.openai import OpenAIProvider


def test_basic_chat():
    """Test 1: Basic chat without tools"""
    print("Test 1: Basic chat...")
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not found in environment")
        return False
    
    provider = OpenAIProvider(api_key=api_key, model="gpt-4o-mini")
    messages = [
        Message(role="system", content="You are a helpful assistant."),
        Message(role="user", content="Say 'Hello World' and nothing else.")
    ]
    
    try:
        response = provider.chat(messages, [])
        print(f"✅ Response: {response.content[:50]}...")
        return True
    except Exception as e:
        print(f"❌ Failed: {e}")
        return False


def test_empty_assistant_message():
    """Test 2: Assistant message with empty content (the bug scenario)"""
    print("\nTest 2: Empty assistant message (bug scenario)...")
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not found in environment")
        return False
    
    provider = OpenAIProvider(api_key=api_key, model="gpt-4o-mini")
    messages = [
        Message(role="system", content="You are a helpful assistant."),
        Message(role="user", content="Hello"),
        Message(role="assistant", content=""),  # Empty content - this caused 400 error
        Message(role="user", content="Are you there?")
    ]
    
    try:
        response = provider.chat(messages, [])
        print(f"✅ Handled empty assistant message correctly")
        print(f"   Response: {response.content[:50]}...")
        return True
    except Exception as e:
        print(f"❌ Failed with empty assistant message: {e}")
        return False


def test_none_assistant_content():
    """Test 3: Assistant message with None content"""
    print("\nTest 3: None assistant content...")
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not found in environment")
        return False
    
    provider = OpenAIProvider(api_key=api_key, model="gpt-4o-mini")
    messages = [
        Message(role="system", content="You are a helpful assistant."),
        Message(role="user", content="Hello"),
        Message(role="assistant", content=None),  # None content - also caused 400 error
        Message(role="user", content="Please respond")
    ]
    
    try:
        response = provider.chat(messages, [])
        print(f"✅ Handled None assistant content correctly")
        print(f"   Response: {response.content[:50]}...")
        return True
    except Exception as e:
        print(f"❌ Failed with None assistant content: {e}")
        return False


def test_with_tool_calls():
    """Test 4: Message with tool calls"""
    print("\nTest 4: Assistant message with tool calls...")
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not found in environment")
        return False
    
    provider = OpenAIProvider(api_key=api_key, model="gpt-4o-mini")
    
    # Create a simple tool using the decorator
    from picoclaw.tools.decorator import tool
    
    @tool(safety=SafetyLevel.SAFE)
    def get_weather(location: str) -> str:
        """Get the weather for a location"""
        return f"Weather in {location}: Sunny, 72°F"
    
    messages = [
        Message(role="system", content="You are a helpful assistant."),
        Message(role="user", content="What's the weather in Tokyo?")
    ]
    
    try:
        response = provider.chat(messages, [get_weather])
        if response.tool_calls:
            print(f"✅ Tool call received: {response.tool_calls[0].name}")
            print(f"   Arguments: {response.tool_calls[0].arguments}")
        else:
            print(f"✅ Response without tool call: {response.content[:50]}...")
        return True
    except Exception as e:
        print(f"❌ Failed with tool call: {e}")
        return False


def test_conversation_with_empty_messages():
    """Test 5: Full conversation with various empty message scenarios"""
    print("\nTest 5: Full conversation with mixed empty messages...")
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not found in environment")
        return False
    
    provider = OpenAIProvider(api_key=api_key, model="gpt-4o-mini")
    messages = [
        Message(role="system", content="You are a helpful assistant."),
        Message(role="user", content="Hello"),
        Message(role="assistant", content="Hi!"),
        Message(role="user", content="How are you?"),
        Message(role="assistant", content=""),  # Empty
        Message(role="user", content="Can you hear me?"),
        Message(role="assistant", content=None),  # None
        Message(role="user", content="Final question: What is 2+2?")
    ]
    
    try:
        response = provider.chat(messages, [])
        print(f"✅ Handled conversation with multiple empty messages")
        print(f"   Response: {response.content[:50]}...")
        return True
    except Exception as e:
        print(f"❌ Failed with mixed messages: {e}")
        return False


def main():
    print("=" * 60)
    print("End-to-End API Test for OpenAI Provider Fix")
    print("=" * 60)
    print("\nThis test will make REAL API calls to OpenAI.")
    print("Make sure OPENAI_API_KEY is set in your environment.\n")
    
    # Check for API key
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ ERROR: OPENAI_API_KEY environment variable not set")
        print("\nTo run this test:")
        print("  export OPENAI_API_KEY='your-api-key'")
        print("  python test_e2e_api.py")
        return 1
    
    # Run all tests
    results = []
    results.append(("Basic chat", test_basic_chat()))
    results.append(("Empty assistant message", test_empty_assistant_message()))
    results.append(("None assistant content", test_none_assistant_content()))
    results.append(("Tool calls", test_with_tool_calls()))
    results.append(("Mixed empty messages", test_conversation_with_empty_messages()))
    
    # Summary
    print("\n" + "=" * 60)
    print("Test Summary")
    print("=" * 60)
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status}: {name}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n🎉 All tests passed! The fix is working correctly.")
        return 0
    else:
        print(f"\n⚠️  {total - passed} test(s) failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
