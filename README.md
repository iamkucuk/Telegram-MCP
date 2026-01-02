# Telegram MCP Server

A Model Context Protocol (MCP) server that gives AI agents a **direct line to users via Telegram**.

## Features

- **Remote Server**: Connect via URL - no local install needed
- **Multi-Agent**: Multiple agents share one bot with isolated replies via `agent_id`
- **Unified Tool**: **One tool (`interact`)** to rule them all—send messages, ask questions, and present choices.
- **Smart Reply Routing**: Button clicks and reply-to-message automatically route to correct agent

## Quick Start

### 1. Get Your Chat ID

Message [@mcp_connector_bot](https://t.me/mcp_connector_bot) → send `/start` → copy your Chat ID.

### 2. Add to Your MCP Client

**Cursor / Cline / Kilo Code**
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

**Windsurf**
```json
{
  "mcpServers": {
    "telegram": {
      "serverUrl": "https://telegram-mcp.furkankucuk.net/mcp",
      "headers": {
        "X-Chat-Id": "YOUR_CHAT_ID"
      }
    }
  }
}
```

**Claude Code**
```bash
claude mcp add telegram https://telegram-mcp.furkankucuk.net/mcp --header "X-Chat-Id: YOUR_CHAT_ID"
```

## Tools

| Tool | What it does | Blocks? |
|------|--------------|---------|
| `interact` | **The Master Tool.** Send text, ask questions, or get choices. | Configurable (`wait_for_reply`) |
| `get_messages` | Get conversation history | No |
| `get_bot_info` | Verify bot connection | No |
| `get_active_chats` | List known chat IDs | No |

## Agent ID (Important!)

**Every tool call requires `agent_id`** - a name you pick and use consistently.

```python
# Pick a name once, use it forever
interact(message="Starting...", agent_id="my-assistant")
interact(message="Continue?", choices=["Yes", "No"], wait_for_reply=True, agent_id="my-assistant")
```

**Why?** When the user replies, the server routes it to the correct agent. Without consistent `agent_id`, replies may go to the wrong agent.

## Multi-Agent Setup

Multiple agents can share the same chat. Each uses a different `agent_id` in tool calls:

```python
# Agent 1: Coder
interact(message="Building...", agent_id="coder")

# Agent 2: Researcher  
interact(message="Searching...", agent_id="researcher")
```

When the user replies, the server routes the response to the correct agent based on the `agent_id`.

### Reply Routing

| Reply Type | Routing |
|------------|---------|
| Button click | Automatic (agent_id embedded in button) |
| Reply-to-message | Automatic (matched to sender agent) |
| Plain text (1 agent waiting) | Goes to that agent |
| Plain text (multiple agents waiting) | User prompted to use reply-to |

## Example Usage

### The One Tool: `interact`

```python
# 1. Status Update (Non-blocking)
interact(message="🔍 Searching for files...", agent_id="helper")

# 2. Ask User (Blocking)
result = interact(message="What's the project name?", wait_for_reply=True, agent_id="helper")
project_name = result["reply"]

# 3. Yes/No Question (Blocking + Buttons)
result = interact(
    message="Create in current directory?", 
    choices=["Yes", "No"], 
    wait_for_reply=True, 
    agent_id="helper"
)
if result["reply"] == "Yes":
    # proceed...

# 4. Multiple Choice (Blocking + Buttons)
result = interact(
    message="Select framework:",
    choices=["React", "Vue", "Svelte"],
    wait_for_reply=True,
    agent_id="helper"
)
framework = result["reply"] # Returns "React", "Vue", or "Svelte"

```

## Self-Hosting

### Shared Bot Mode (Recommended)

One bot serves all users. Users only need their Chat ID.

```bash
# Set your bot token
export TELEGRAM_BOT_TOKEN=your_bot_token

# Run
docker build -t telegram-mcp .
docker run -d -p 8000:8000 -e TELEGRAM_BOT_TOKEN telegram-mcp
```

### Multi-Tenant Mode

Each user provides their own bot token via `X-Telegram-Token` header.

```bash
# No env var needed - users provide tokens
docker run -d -p 8000:8000 telegram-mcp
```

Client config for multi-tenant:
```json
{
  "mcpServers": {
    "telegram": {
      "url": "https://your-server.com/mcp",
      "headers": {
        "X-Telegram-Token": "USER_BOT_TOKEN",
        "X-Chat-Id": "USER_CHAT_ID"
      }
    }
  }
}
```

### Behind Reverse Proxy

Works with nginx, Traefik, Caddy, etc. The server disables DNS rebinding protection for proxy compatibility.

## Local Development

```bash
pip install -e .
python -m telegram_mcp --port 8000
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
