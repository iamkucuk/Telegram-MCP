# Telegram MCP - Project Rules

## Project Overview
This is a monorepo for **telegram-mcp**, an MCP server that lets AI agents communicate with users via Telegram.

### Repository URLs
- **Main Repo**: https://github.com/iamkucuk/Telegram-MCP
- **GitHub Pages**: https://iamkucuk.github.io/Telegram-MCP/
- **Juno Landing**: https://telegram-mcp.furkankucuk.net
- **Feedback/Issues**: https://github.com/iamkucuk/Telegram-MCP-Feedback
- **PyPI**: https://pypi.org/project/telegram-mcp/

### Architecture
```
┌─────────────────┐     stdio     ┌─────────────────┐
│  MCP Client     │◄─────────────►│  telegram-mcp   │
│  (Antigravity)  │               │  (pip install)  │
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

## Monorepo Structure
```
telegram-mcp/
├── client/                 # PyPI package "telegram-mcp"
│   ├── pyproject.toml      # Package config
│   ├── README.md           # PyPI documentation  
│   └── telegram_mcp/
│       └── __init__.py     # ~220 lines, thin HTTP client
│
├── server/                 # Backend API (deployed on Juno)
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
├── README.md               # Main documentation
├── gh-pages (branch)       # Landing page for GitHub Pages
└── .agent/                 # Agent configuration
```

## Deployment Information

### Server
- **Host**: Juno (45.152.161.163)
- **Domain**: telegram-mcp.furkankucuk.net
- **Container**: telegram-mcp-server
- **Port**: 8000 (internal), proxied via Nginx Proxy Manager
- **Environment**: TELEGRAM_BOT_TOKEN (set in container)

### GitHub Pages
- **URL**: https://iamkucuk.github.io/Telegram-MCP/
- **Source**: gh-pages branch with index.html

### Client (PyPI)
- **Package**: telegram-mcp
- **Version**: 0.2.1
- **PyPI**: https://pypi.org/project/telegram-mcp/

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

### When Modifying the Server
1. Edit files in `server/telegram_mcp/`
2. Deploy: `rsync -avz server/ juno:/home/furkan/deployments/telegram-mcp/`
3. Rebuild: `ssh juno "cd /home/furkan/deployments/telegram-mcp && docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d"`

### Keep in Sync
When adding a new API endpoint:
1. Add route in `server/telegram_mcp/__main__.py`
2. Add corresponding tool in `client/telegram_mcp/__init__.py`
3. Update README.md files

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

## Common Tasks

### Test locally
```bash
pip install -e client/
# Then reload Antigravity
```

### Check server logs
```bash
ssh juno "docker logs telegram-mcp --tail 50"
```

### Restart server
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp && docker compose -f docker-compose.prod.yml restart"
```
