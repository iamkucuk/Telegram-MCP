# Telegram MCP

Enable AI agents to communicate with users via Telegram.

This monorepo contains:
- **`client/`** - Thin MCP client (installable via `pip install telegram-mcp`)
- **`server/`** - Backend API server (deployed at telegram-mcp.furkankucuk.net)

## Quick Start

### For Users (Install the Client)

```bash
pip install telegram-mcp
```

Configure your MCP client (e.g., Antigravity, Claude Desktop):

```json
{
  "telegram": {
    "command": "telegram-mcp",
    "env": {
      "TELEGRAM_CHAT_ID": "your-chat-id"
    }
  }
}
```

**Get your chat ID:**
1. Message [@agent_comm_mcp_bot](https://t.me/agent_comm_mcp_bot) on Telegram
2. Send `/start` to get your chat ID

That's it! The client connects to our hosted server - no bot token needed.

### For Developers (Local Setup)

```bash
# Clone the repo
git clone https://github.com/iamkucuk/telegram-mcp
cd telegram-mcp

# Install client in development mode
pip install -e client/

# Run server locally (optional)
cd server
docker-compose up -d
```

## Tools

| Tool | Description |
|------|-------------|
| `interact(project_name, session_name, message, ...)` | Send message with headers, optionally wait for reply |
| `get_messages(limit)` | Get recent conversation history |

### interact() Parameters

| Parameter | Required | Description |
|-----------|----------|-------------|
| `project_name` | ✅ Yes | Project/repository name (shown in header) |
| `session_name` | ✅ Yes | Current task/session context (shown in header) |
| `message` | No | Text message to send |
| `wait_for_reply` | No | If True, block until user replies |
| `choices` | No | Button labels for quick replies |
| `media_type` | No | "photo", "video", "audio", or "document" |
| `media_url` | No | URL of media to send |
| `media_path` | No | Local file path to send |

## Message Format

Messages appear with a header showing context:

```
🤖 my-project • 📋 Fix login bug
────────────────────
Your message content here...

⏳ Waiting for your reply...
```

## Examples

```python
# Send a status update
interact("my-project", "Deploy", "Working on your task...")

# Ask a question and acknowledge the response
result = interact("my-project", "Code review", "What should I do next?", wait_for_reply=True)
interact("my-project", "Code review", f"Got it! Working on: {result['reply']}")
# ... then do the actual work

# Yes/No confirmation with acknowledgement
result = interact("my-project", "Cleanup", "Delete the file?", choices=["Yes", "No"], wait_for_reply=True)
if result["reply"] == "Yes":
    interact("my-project", "Cleanup", "Deleting now...")
    # ... perform deletion

# Send an image
interact("my-project", "Results", "Look at this!", media_type="photo", media_url="https://example.com/image.jpg")

# Send a local file
interact("my-project", "Export", "Here's the report", media_type="document", media_path="/path/to/report.pdf")

# IMPORTANT: Always end with wait_for_reply to keep the loop alive!
interact("my-project", "Complete", "Done! What's next?", wait_for_reply=True)
```

## Agent Guidelines

The MCP server instructs AI agents to follow these rules:

1. **USE TELEGRAM FOR EVERYTHING** - All status updates, questions, results go through `interact()`
2. **ALWAYS END WITH `wait_for_reply=True`** - Never just end; keep the conversation alive
3. **ACKNOWLEDGE IMMEDIATELY** - After receiving a reply, send acknowledgement before doing work
4. **USE MEANINGFUL HEADERS** - `project_name` = repo name, `session_name` = current task

**User Reply Requirement**: Users must **swipe the message** in Telegram to reply. This ensures replies are routed correctly when multiple agents are active.

## Architecture

```
┌─────────────────┐     stdio     ┌─────────────────┐
│  MCP Client     │◄─────────────►│  telegram-mcp   │
│  (Antigravity)  │               │  (local pip)    │
└─────────────────┘               └────────┬────────┘
                                           │ HTTPS
                                           ▼
                                  ┌─────────────────┐
                                  │  API Server     │
                                  │  (hosted)       │
                                  └────────┬────────┘
                                           │
                                           ▼
                                  ┌─────────────────┐
                                  │  Telegram API   │
                                  └─────────────────┘
```

**Benefits:**
- ✅ No bot token needed locally
- ✅ No session conflicts (stdio transport)
- ✅ Works with any proxy timeout (polling)
- ✅ Secure - only chat_id required
- ✅ Message headers show project and task context
- ✅ Precision routing for button clicks (message_id based)

## Project Structure

```
telegram-mcp/
├── client/                 # PyPI package "telegram-mcp"
│   ├── pyproject.toml
│   ├── README.md
│   └── telegram_mcp/
│       └── __init__.py     # ~260 lines, all client code
│
├── server/                 # Backend (deployed on Juno)
│   ├── telegram_mcp/       # Full server code
│   ├── landing/            # Landing page
│   ├── Dockerfile
│   ├── docker-compose.prod.yml
│   └── pyproject.toml
│
└── README.md               # This file
```

## Self-Hosting

If you want to run your own server:

1. Create a Telegram bot via [@BotFather](https://t.me/BotFather)
2. Set environment variables:
   ```bash
   export TELEGRAM_BOT_TOKEN=your-bot-token
   ```
3. Deploy the server:
   ```bash
   cd server
   docker-compose -f docker-compose.prod.yml up -d
   ```
4. Point the client to your server:
   ```json
   {
     "telegram": {
       "command": "telegram-mcp",
       "env": {
         "TELEGRAM_SERVER_URL": "https://your-server.com",
         "TELEGRAM_CHAT_ID": "your-chat-id"
       }
     }
   }
   ```

## Changelog

### v0.6.1 (2026-01-15)
- Improved agent instructions for continuous interaction
- Added rules for always using `wait_for_reply=True` at task end

### v0.6.0 (2026-01-15)
- **Breaking**: `project_name` and `session_name` are now mandatory parameters
- Renamed `agent_name` to `project_name` for clarity
- Message headers: `🤖 project-name • 📋 session-name`
- Visual separator line between header and message
- Waiting indicator: `⏳ Waiting for your reply...`
- Fixed button routing with message_id-based precision routing

## License

MIT
