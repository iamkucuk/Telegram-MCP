---
inclusion: always
---

# Telegram MCP - Project Overview

## Monorepo Structure

```
telegram-mcp/
├── client/                 # PyPI package "telegram-mcp"
│   ├── pyproject.toml      # Package config
│   ├── README.md           # PyPI documentation  
│   └── telegram_mcp/
│       └── __init__.py     # ~220 lines, thin HTTP client
│
├── server/                 # Backend API (Python - Legacy)
│   ├── telegram_mcp/       # Full server code
│   │   ├── __main__.py     # Entry point, API routes
│   │   ├── server.py       # MCP tools, message logic
│   │   ├── telegram_client.py  # Telegram Bot API wrapper
│   │   ├── response_manager.py # Blocking reply mechanism
│   │   ├── client_manager.py   # Multi-tenant client management
│   │   └── message_store.py    # Message history
│   ├── landing/            # Landing page HTML
│   ├── Dockerfile
│   ├── docker-compose.prod.yml
│   └── pyproject.toml
│
├── server-ts/              # Backend API (TypeScript - Production)
│   ├── src/
│   │   ├── index.ts        # Entry point
│   │   ├── app.ts          # Express app
│   │   ├── telegram-client.ts
│   │   ├── response-manager.ts
│   │   ├── client-manager.ts
│   │   ├── message-store.ts
│   │   └── utils/          # Markdown, table rendering
│   ├── landing/            # Landing page HTML
│   ├── Dockerfile
│   └── docker-compose.prod.yml
│
├── README.md               # Main documentation
├── ARCHITECTURE.md         # Technical architecture
├── .kiro/                  # Kiro steering files
├── .agent/                 # Other agent configurations
└── .claude/                # Claude-specific rules
```

## API Endpoints (Server)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/interact` | POST | Send message, optionally wait for reply |
| `/api/media` | POST | Send photo/video/audio/document |
| `/api/file` | GET | Get download URL for file_id |
| `/api/poll` | GET | Poll for reply (used by client) |
| `/api/messages` | GET | Get message history |
| `/health` | GET | Health check |
| `/mcp` | * | MCP streamable HTTP (legacy) |

## Development Guidelines

### When Modifying the Client
1. Edit `client/telegram_mcp/__init__.py`
2. Bump version in `client/pyproject.toml`
3. Test locally: `pip install -e client/`
4. Build: `cd client && python -m build`
5. Publish: `twine upload client/dist/*`

### When Modifying the Server (TypeScript - Production)
1. Edit files in `server-ts/src/`
2. Build locally: `cd server-ts && npm run build`
3. Deploy: `rsync -avz --exclude 'node_modules' --exclude '.git' server-ts/ juno:/home/furkan/deployments/telegram-mcp-ts/`
4. Rebuild: `ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml up -d --build"`

### When Modifying the Server (Python - Legacy)
1. Edit files in `server/telegram_mcp/`
2. Deploy: `rsync -avz server/ juno:/home/furkan/deployments/telegram-mcp/`
3. Rebuild: `ssh juno "cd /home/furkan/deployments/telegram-mcp && docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d"`

### Keep in Sync
When adding a new API endpoint:
1. Add route in server (`server-ts/src/app.ts` or `server/telegram_mcp/__main__.py`)
2. Add corresponding tool in `client/telegram_mcp/__init__.py`
3. Update README.md files

## Common Tasks

### Test locally
```bash
pip install -e client/
# Then reload Kiro or restart MCP server
```

### Check server logs
```bash
ssh juno "docker logs telegram-mcp --tail 50"
```

### Restart server
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml restart"
```

### Deploy server (quick)
```bash
cd server-ts && npm run build && cd .. && rsync -avz --exclude 'node_modules' --exclude '.git' server-ts/ juno:/home/furkan/deployments/telegram-mcp-ts/ && ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml up -d --build"
```

### Publish client to PyPI
```bash
cd client && rm -rf dist/ && python -m build && twine check dist/* && twine upload dist/*
```

## Key Design Decisions

### Why stdio transport for client?
- No session conflicts (unlike HTTP SSE)
- Works reliably with any MCP client
- No timeout issues

### Why polling for wait_for_reply?
- Nginx Proxy Manager has 60s timeout
- Polling works around this limitation
- Client polls `/api/poll` every 5 seconds

### Why thin client + server architecture?
- Users don't need bot tokens locally
- Centralized Telegram logic
- Simpler client dependencies (just httpx)

### Why TypeScript rewrite?
- Better type safety
- More maintainable
- Better ecosystem for web services
- Easier to add features like markdown rendering
