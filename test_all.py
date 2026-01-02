#!/usr/bin/env python3
"""End-to-end test script for Telegram MCP Server (New Unified Tool)."""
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
    try:
        if "result" in data and "content" in data["result"]:
            content_text = data["result"]["content"][0]["text"]
            return json.loads(content_text)
        else:
            print(f"Error parsing response: {data}")
            return None
    except Exception as e:
        print(f"Error parsing result content: {e}, Content: {data}")
        return None


def main():
    # Initialize session
    print("1. Initializing MCP session...")
    try:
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
    except requests.RequestException as e:
        print(f"❌ Failed to connect to server at {BASE_URL}. ensure it's running (python -m telegram_mcp --http --port 8765). Error: {e}")
        return

    if not session_id:
        print("❌ Failed to get session ID")
        return

    print(f"   ✅ Session: {session_id[:20]}...")

    # Test health check
    print("\n2. Testing health check...")
    health = requests.get("http://127.0.0.1:8765/health", timeout=5)
    print(f"   ✅ Health: {health.json()}")

    # Test get_bot_info
    print("\n3. Testing get_bot_info...")
    result = call_tool(session_id, "get_bot_info")
    print(f"   ✅ Bot: @{result['bot']['username']}")

    # Test interact (Status)
    print("\n4. Testing interact (Status Update)...")
    result = call_tool(session_id, "interact", {
        "chat_id": CHAT_ID,
        "message": "🧪 *Test 1: Status Update*\n\nThis is a non-blocking update via `interact`.",
        "wait_for_reply": False
    })
    print(f"   ✅ Message sent: ID {result['message_id']}")

    # Test interact (Yes/No)
    print("\n5. Testing interact (Yes/No - click a button!)...")
    result = call_tool(session_id, "interact", {
        "chat_id": CHAT_ID,
        "message": "🧪 *Test 2: Yes/No*\n\nDo you like the new unified tool?",
        "choices": ["Yes", "No"],
        "wait_for_reply": True
    })
    print(f"   ✅ Response: {result['reply']}")

    # Test interact (Multiple Choice)
    print("\n6. Testing interact (Multiple Choice - click a button!)...")
    result = call_tool(session_id, "interact", {
        "chat_id": CHAT_ID,
        "message": "🧪 *Test 3: Multiple Choice*\n\nThis uses button indices internally:",
        "choices": ["Option A", "Option B", "Option C"],
        "wait_for_reply": True
    })
    print(f"   ✅ Choice: {result['reply']}")

    # Test interact (Confirm)
    print("\n7. Testing interact (Confirmation - click a button!)...")
    result = call_tool(session_id, "interact", {
        "chat_id": CHAT_ID,
        "message": "⚠️ *Test 4: Confirmation*\n\nThis is a manual confirmation dialog using `interact`.",
        "choices": ["Confirm", "Cancel"],
        "wait_for_reply": True
    })
    print(f"   ✅ Response: {result['reply']}")

    # Final message
    print("\n8. Sending completion message...")
    call_tool(session_id, "interact", {
        "chat_id": CHAT_ID,
        "message": "✅ *All tests completed successfully!*\n\nThe unified `interact` tool works!",
        "wait_for_reply": False
    })
    print("   ✅ Done!")

    print("\n" + "=" * 50)
    print("🎉 ALL TESTS PASSED!")
    print("=" * 50)


if __name__ == "__main__":
    main()
