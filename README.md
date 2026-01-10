# Telegram MCP Server

A Model Context Protocol (MCP) server that gives AI agents a **direct line to users via Telegram**.

## Features

- **Two Transports**: Run locally (stdio) or connect to hosted server (HTTP)
- **Unified Tool**: One tool (`interact`) to send messages, ask questions, and present choices
- **Blocking Replies**: Wait for user response with `wait_for_reply=True`
- **Multi-Agent**: Multiple agents share one bot with isolated replies via `agent_id`

## Installation

### Option 1: Local Installation (Recommended)

Install the package and run as a local MCP server. **No session conflicts, no timeouts.**

```bash
pip install telegram-mcp
```

Then configure your MCP client:

**Claude Desktop / Cursor / Cline**
```json
{
  "mcpServers": {
    "telegram": {
      "command": "telegram-mcp",
      "env": {
        "TELEGRAM_BOT_TOKEN": "your-bot-token",
        "TELEGRAM_CHAT_ID": "your-chat-id"
      }
    }
  }
}
```

**Get your credentials:**
1. Create a bot via [@BotFather](https://t.me/BotFather) → copy the token
2. Message your bot, then get your chat ID from [@mcp_connector_bot](https://t.me/mcp_connector_bot)

### Option 2: Remote HTTP Server

Connect to the hosted server - no local install needed.

```json
{
  "mcpServers": {
    "telegram": {
      "url": "https://telegram-mcp.furkankucuk.net/mcp",
      "headers": {
        "X-Chat-Id": "YOUR_CHAT_ID"
      }
    }
  }
}
```

> **Note:** HTTP mode may have connection issues with long-running sessions. Use local installation for more reliable blocking operations.

## Tools

| Tool | What it does | Blocks? |
|------|--------------|---------|
| `interact` | Send text, ask questions, or get choices | Configurable (`wait_for_reply`) |
| `get_messages` | Get conversation history | No |

## Usage Examples

```python
# Status update (non-blocking)
interact(message="🔍 Searching...")

# Ask a question (blocking)
result = interact(message="What's the project name?", wait_for_reply=True)
name = result["reply"]

# Yes/No with buttons (blocking)
result = interact(
    message="Delete this file?", 
    choices=["Yes", "No"], 
    wait_for_reply=True
)
if result["reply"] == "Yes":
    # proceed...

# Keep the loop alive (for Telegram mode)
result = interact(message="Done! What's next?", wait_for_reply=True)
# The user's reply IS their next request - continue working on it
```

## Self-Hosting

### Docker

```bash
# Build and run
docker build -t telegram-mcp .
docker run -d -p 8000:8000 \
  -e TELEGRAM_BOT_TOKEN=your-token \
  telegram-mcp --http
```

### Direct

```bash
pip install telegram-mcp

# Stdio mode (for local MCP clients)
TELEGRAM_BOT_TOKEN=your-token TELEGRAM_CHAT_ID=your-id telegram-mcp

# HTTP mode (for remote access)
TELEGRAM_BOT_TOKEN=your-token telegram-mcp --http --port 8000
```

## Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) for design details.

## Feedback & Feature Requests

Found a bug? Have an idea? Visit the [feedback repo](https://github.com/iamkucuk/telegram-mcp-server-feedback):
- [Report a bug](https://github.com/iamkucuk/telegram-mcp-server-feedback/issues/new?template=bug_report.md)
- [Request a feature](https://github.com/iamkucuk/telegram-mcp-server-feedback/issues/new?template=feature_request.md)
- [Join discussions](https://github.com/iamkucuk/telegram-mcp-server-feedback/discussions)

## License

MIT
