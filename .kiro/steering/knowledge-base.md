---
inclusion: always
---

# Telegram MCP - Knowledge Base

## What is this project?

**telegram-mcp** enables AI agents to communicate with users via Telegram. It consists of:
- A **thin client** (installed locally via pip) that forwards requests to a server
- A **backend server** (running on Juno) that handles Telegram API calls
- A **TypeScript rewrite** (server-ts) that's the current production version

## Architecture

```
┌─────────────────┐     stdio     ┌─────────────────┐
│  MCP Client     │◄─────────────►│  telegram-mcp   │
│  (Kiro/Claude)  │               │  (pip install)  │
└─────────────────┘               └────────┬────────┘
                                           │ HTTPS
                                           ▼
                                  ┌─────────────────┐
                                  │  API Server     │
                                  │  (Juno)         │
                                  └────────┬────────┘
                                           │
                                           ▼
                                  ┌─────────────────┐
                                  │  Telegram API   │
                                  └─────────────────┘
```

## Message Flow

### Send (non-blocking)
1. Agent calls `interact("Hello!")` in Kiro
2. Client (stdio) receives the MCP tool call
3. Client makes HTTP POST to `https://telegram-mcp.furkankucuk.net/api/interact`
4. Server receives request, extracts chat_id from header
5. Server sends message to Telegram via Bot API
6. User receives message in Telegram app

### Receive (blocking)
1. Agent calls `interact("What's next?", wait_for_reply=True)`
2. Client POSTs to `/api/interact`, gets back `request_id`
3. Client starts polling `/api/poll?request_id=xxx` every 5 seconds
4. Server has a pending Future waiting for this request
5. Each poll refreshes the TTL (sliding window timeout)
6. User replies in Telegram
7. Telegram Bot's polling receives the update
8. Server resolves the Future with the reply text
9. Next poll from client gets the completed response
10. Client returns reply to agent

**Timeout behavior**: If the agent stops polling for 1 hour (default), the request expires and is cleaned up. This detects abandoned agents while allowing indefinite waiting as long as the agent is active.

## Key Design Decisions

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

### Server (TypeScript - Production)
Located in `server-ts/`:
- `src/index.ts` - Entry point, starts both HTTP and Telegram polling
- `src/app.ts` - Express app with routes and middleware
- `src/telegram-client.ts` - Telegram Bot API wrapper
- `src/response-manager.ts` - Blocking reply mechanism (Future-based)
- `src/client-manager.ts` - Multi-tenant client management
- `src/message-store.ts` - Message history
- `src/analytics.ts` - Usage tracking

### Server (Python - Legacy)
Located in `server/telegram_mcp/`:
- `__main__.py` - Entry point, Starlette app
- `server.py` - MCP tools definitions
- `telegram_client.py` - Telegram Bot API wrapper
- `response_manager.py` - Blocking reply mechanism
- `client_manager.py` - Multi-tenant client management
- `message_store.py` - Message history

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
| REQUEST_TTL | No | Sliding window timeout in seconds (default: 3600 = 1 hour, refreshed on each poll) |

## Deployment Details

### Server Location
- **Host**: Juno (juno in SSH config = 45.152.161.163)
- **Path**: `/home/furkan/deployments/telegram-mcp-ts/`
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

## Repository URLs
- **Main Repo**: https://github.com/iamkucuk/Telegram-MCP
- **GitHub Pages**: https://iamkucuk.github.io/Telegram-MCP/
- **Juno Landing**: https://telegram-mcp.furkankucuk.net
- **Feedback/Issues**: https://github.com/iamkucuk/Telegram-MCP-Feedback
- **PyPI**: https://pypi.org/project/telegram-mcp/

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
- Usually an exception in the handler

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
