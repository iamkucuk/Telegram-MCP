#!/usr/bin/env python3
"""End-to-end test script for Telegram MCP Server."""
import requests
import json
import sys

CHAT_ID = 1567766518
BASE_URL = "http://127.0.0.1:8765/mcp"
HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def parse_sse(text):
    for line in text.strip().split("\n"):
        if line.startswith("data: "):
            return json.loads(line[6:])
    return None


def call_tool(session_id, name, args=None):
    HEADERS["Mcp-Session-Id"] = session_id
    resp = requests.post(
        BASE_URL,
        json={"jsonrpc": "2.0", "method": "tools/call", "params": {"name": name, "arguments": args or {}}, "id": 1},
        headers=HEADERS,
        timeout=120,
    )
    data = parse_sse(resp.text)
    return json.loads(data["result"]["content"][0]["text"])


def main():
    # Initialize session
    print("1. Initializing MCP session...")
    resp = requests.post(
        BASE_URL,
        json={
            "jsonrpc": "2.0",
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "1.0"}},
            "id": 1,
        },
        headers=HEADERS,
        timeout=10,
    )
    session_id = resp.headers.get("Mcp-Session-Id")
    print(f"   ✅ Session: {session_id[:20]}...")

    # Test health check
    print("\n2. Testing health check...")
    health = requests.get("http://127.0.0.1:8765/health", timeout=5)
    print(f"   ✅ Health: {health.json()}")

    # Test get_bot_info
    print("\n3. Testing get_bot_info...")
    result = call_tool(session_id, "get_bot_info")
    print(f"   ✅ Bot: @{result['bot_username']}")

    # Test send_update with Markdown
    print("\n4. Testing send_update with Markdown...")
    result = call_tool(session_id, "send_update", {
        "chat_id": CHAT_ID,
        "message": "🧪 *Test 1: Markdown*\n\nThis is _italic_ and `code`.",
    })
    print(f"   ✅ Message sent: ID {result['message_id']}")

    # Test send_photo
    print("\n5. Testing send_photo...")
    result = call_tool(session_id, "send_photo", {
        "chat_id": CHAT_ID,
        "photo_url": "https://picsum.photos/300/200",
        "caption": "🧪 *Test 2: Photo*",
    })
    print(f"   ✅ Photo sent: ID {result['message_id']}")

    # Test ask_yes_no
    print("\n6. Testing ask_yes_no (click a button in Telegram!)...")
    result = call_tool(session_id, "ask_yes_no", {
        "chat_id": CHAT_ID,
        "question": "🧪 *Test 3: Yes/No*\n\nDo you see this message with buttons?",
    })
    print(f"   ✅ Response: {result['answer']} (is_yes={result['is_yes']})")

    # Test ask_choice
    print("\n7. Testing ask_choice (click a button in Telegram!)...")
    result = call_tool(session_id, "ask_choice", {
        "chat_id": CHAT_ID,
        "question": "🧪 *Test 4: Multiple Choice*\n\nPick your favorite:",
        "choices": ["Option A", "Option B", "Option C"],
    })
    print(f"   ✅ Choice: {result['choice']} (index={result['index']})")

    # Test confirm_action
    print("\n8. Testing confirm_action (click a button in Telegram!)...")
    result = call_tool(session_id, "confirm_action", {
        "chat_id": CHAT_ID,
        "action_description": "🧪 *Test 5: Confirmation*\n\nThis is a test confirmation dialog.",
    })
    print(f"   ✅ Confirmed: {result['confirmed']}")

    # Final message
    print("\n9. Sending completion message...")
    call_tool(session_id, "send_update", {
        "chat_id": CHAT_ID,
        "message": "✅ *All tests completed successfully!*\n\nThe Telegram MCP Server is working correctly.",
    })
    print("   ✅ Done!")

    print("\n" + "=" * 50)
    print("🎉 ALL TESTS PASSED!")
    print("=" * 50)


if __name__ == "__main__":
    main()
