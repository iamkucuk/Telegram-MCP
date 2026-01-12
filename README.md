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
| `interact(message, wait_for_reply, choices)` | Send message, optionally wait for reply |
| `send_media(type, url, caption)` | Send photo, video, audio, or document |
| `get_file_url(file_id)` | Get download URL for a file |
| `get_messages(limit)` | Get recent conversation history |

## Examples

```python
# Send a status update
interact("Working on your task...")

# Ask a question and acknowledge the response
result = interact("What should I do next?", wait_for_reply=True)
interact(f"Got it! Working on: {result['reply']}")  # Always acknowledge!
# ... then do the actual work

# Yes/No confirmation with acknowledgement
result = interact("Delete the file?", choices=["Yes", "No"], wait_for_reply=True)
if result["reply"] == "Yes":
    interact("Deleting now...")  # Acknowledge before action!
    # ... perform deletion

# Send an image
send_media("photo", "https://example.com/image.jpg", "Look at this!")

# Send a document
send_media("document", "https://example.com/report.pdf", "Here's the report")
```

**Important**: After receiving a user reply, always send an acknowledgement immediately so the user knows their input was received!

**User Reply Requirement**: Users must **swipe the message** in Telegram to reply. This ensures replies are routed to the correct request when multiple agents are active.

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

## Project Structure

```
telegram-mcp/
├── client/                 # PyPI package "telegram-mcp"
│   ├── pyproject.toml
│   ├── README.md
│   └── telegram_mcp/
│       └── __init__.py     # ~220 lines, all client code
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

## License

MIT
