# Telegram MCP - Knowledge Base

## What is this project?

**telegram-mcp** enables AI agents to communicate with users via Telegram. It consists of:
- A **thin client** (installed locally via pip) that forwards requests to a server
- A **backend server** (running on Juno) that handles Telegram API calls

## How it works

### Message Flow (send)
1. Agent calls `interact("Hello!")` in Antigravity
2. Client (stdio) receives the MCP tool call
3. Client makes HTTP POST to `https://telegram-mcp.furkankucuk.net/api/interact`
4. Server receives request, extracts chat_id from header
5. Server sends message to Telegram via Bot API
6. User receives message in Telegram app

### Message Flow (receive)
1. Agent calls `interact("What's next?", wait_for_reply=True)`
2. Client POSTs to `/api/interact`, gets back `request_id`
3. Client starts polling `/api/poll?request_id=xxx`
4. Server has a pending Future waiting for this request
5. User replies in Telegram
6. Telegram Bot's polling receives the update
7. Server resolves the Future with the reply text
8. Next poll from client gets the completed response
9. Client returns reply to agent

### Why this architecture?

| Problem | Solution |
|---------|----------|
| MCP HTTP has session conflicts (409 Conflict) | Use stdio transport |
| Nginx proxy has 60s timeout | Use polling instead of long-poll |
| Users shouldn't manage bot tokens | Server handles the bot token |
| Need isolation between users | Enforce chat_id in headers |

## Key Components

### Client (`client/telegram_mcp/__init__.py`)
- ~220 lines of code
- Uses `httpx` for HTTP requests
- Uses `mcp` library for stdio transport
- Polls for replies every 5 seconds

### Server Entry Point (`server/telegram_mcp/__main__.py`)
- Starlette app with routes
- AuthMiddleware extracts X-Chat-Id header
- API handlers for interact, media, poll, messages

### Telegram Client (`server/telegram_mcp/telegram_client.py`)
- Wraps python-telegram-bot library
- Handles long-polling for updates
- Methods: send_message, send_photo, send_video, send_audio, send_document

### Response Manager (`server/telegram_mcp/response_manager.py`)
- Manages pending requests (asyncio.Future)
- Maps request_id to chat_id and agent_id
- Resolves futures when Telegram updates arrive

### Client Manager (`server/telegram_mcp/client_manager.py`)
- Manages TelegramClient instances
- Per-token client isolation
- Context management for request handling

## Environment Variables

### Client (local)
| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| TELEGRAM_CHAT_ID | Yes | - | Your Telegram chat ID |
| TELEGRAM_SERVER_URL | No | https://telegram-mcp.furkankucuk.net | API server URL |

### Server (Juno)
| Variable | Required | Description |
|----------|----------|-------------|
| TELEGRAM_BOT_TOKEN | Yes | Bot token from @BotFather |
| ANALYTICS_PATH | No | Path to analytics JSON file |

## Deployment Details

### Server Location
- **Host**: Juno (juno in SSH config = 45.152.161.163)
- **Path**: `/home/furkan/deployments/telegram-mcp/`
- **Container**: telegram-mcp
- **Network**: proxy-net (shared with Nginx Proxy Manager)

### Nginx Proxy Manager
- **Domain**: telegram-mcp.furkankucuk.net
- **Backend**: telegram-mcp:8000
- **SSL**: Let's Encrypt auto-renewed

### PyPI Package
- **Name**: telegram-mcp
- **Current Version**: 0.2.1
- **URL**: https://pypi.org/project/telegram-mcp/

## Troubleshooting

### "X-Chat-Id header required"
- Client isn't sending the header
- Check TELEGRAM_CHAT_ID env var is set

### "Request not found or expired"
- The request_id doesn't exist in pending map
- Either already resolved or never created
- Check if server was restarted

### 504 Gateway Timeout
- Nginx timeout (shouldn't happen with polling)
- If it happens, check if client is using polling correctly

### "Server error: 500"
- Check server logs: `ssh juno "docker logs telegram-mcp --tail 50"`
- Usually a Python exception in the handler

### Container won't start
- Check if TELEGRAM_BOT_TOKEN is set
- Check logs: `ssh juno "docker logs telegram-mcp"`

## Testing

### Test interact (no wait)
```python
# Via MCP tool
interact("Test message")
```

### Test interact (with wait)
```python
# Via MCP tool - will block until user replies in Telegram
result = interact("Reply to this", wait_for_reply=True)
print(result["reply"])
```

### Test via curl
```bash
# Health check
curl https://telegram-mcp.furkankucuk.net/health

# Send message
curl -X POST https://telegram-mcp.furkankucuk.net/api/interact \
  -H "Content-Type: application/json" \
  -H "X-Chat-Id: 1567766518" \
  -d '{"message": "Test from curl"}'

# Send photo
curl -X POST https://telegram-mcp.furkankucuk.net/api/media \
  -H "Content-Type: application/json" \
  -H "X-Chat-Id: 1567766518" \
  -d '{"type": "photo", "url": "https://example.com/image.jpg"}'
```
