# Telegram MCP Server

A Model Context Protocol (MCP) server that gives AI agents a **direct line to users via Telegram**.

## Features

- **Remote Server**: Connect via URL - no local install needed
- **Multi-Agent**: Multiple agents share one bot with isolated replies via `agent_id`
- **Blocking Tools**: `ask_user`, `ask_yes_no`, `ask_choice`, `confirm_action` wait for user response
- **Non-Blocking Tools**: `send_update`, `send_photo` fire-and-forget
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
| `send_update` | Tell the user something | No |
| `ask_user` | Ask and wait for free-form reply | Yes |
| `ask_yes_no` | Yes/No buttons, wait for click | Yes |
| `ask_choice` | Multiple choice buttons, wait for click | Yes |
| `confirm_action` | Confirm/Cancel before risky action | Yes |
| `send_photo` | Send an image | No |
| `get_messages` | Get conversation history | No |
| `get_bot_info` | Verify bot connection | No |
| `get_active_chats` | List known chat IDs | No |

## Agent ID (Important!)

**Every tool call requires `agent_id`** - a name you pick and use consistently.

```python
# Pick a name once, use it forever
send_update(message="Starting...", agent_id="my-assistant")
ask_yes_no(question="Continue?", agent_id="my-assistant")
```

**Why?** When the user replies, the server routes it to the correct agent. Without consistent `agent_id`, replies may go to the wrong agent.

## Multi-Agent Setup

Multiple agents can share the same chat. Each uses a different `agent_id` in tool calls:

```python
# Agent 1: Coder
send_update(message="Building...", agent_id="coder")

# Agent 2: Researcher  
send_update(message="Searching...", agent_id="researcher")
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

```python
# Keep user informed
send_update(message="🔍 Searching for files...", agent_id="helper")

# Ask for input
result = ask_user(message="What's the project name?", agent_id="helper")
project_name = result["reply"]

# Yes/No question
result = ask_yes_no(question="Create in current directory?", agent_id="helper")
if result["is_yes"]:
    # proceed

# Multiple choice
result = ask_choice(
    question="Select framework:",
    choices=["React", "Vue", "Svelte"],
    agent_id="helper"
)
framework = result["choice"]

# Confirm before dangerous action
result = confirm_action(
    action_description="Delete all files in /tmp",
    agent_id="helper"
)
if result["confirmed"]:
    # user approved

# Send completion
send_update(message="✅ Done!", agent_id="helper")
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
