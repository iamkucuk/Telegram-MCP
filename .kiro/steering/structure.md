# Project Structure

```
telegram-mcp/
├── telegram_mcp/              # Main package
│   ├── __init__.py            # Package exports (create_server, mcp)
│   ├── __main__.py            # Entry point, CLI args, middleware, lifespan
│   ├── server.py              # FastMCP tools definitions (all MCP tools)
│   ├── client_manager.py      # Multi-tenant client management, context vars
│   ├── telegram_client.py     # Telegram Bot API wrapper, long polling
│   ├── response_manager.py    # Blocking call correlation (Future-based)
│   ├── message_store.py       # In-memory chat history
│   └── analytics.py           # Usage tracking with file persistence
├── landing/
│   └── index.html             # Landing page served at /
├── test_all.py                # End-to-end integration test
├── pyproject.toml             # Project config, dependencies
├── Dockerfile                 # Multi-stage Alpine build
├── docker-compose.yml         # Development compose
├── docker-compose.prod.yml    # Production compose
└── .env.example               # Environment template
```

## Module Responsibilities

| Module | Purpose |
|--------|---------|
| `__main__.py` | CLI parsing, Starlette app setup, AuthMiddleware |
| `server.py` | All MCP tool definitions (`@mcp.tool()` decorators) |
| `client_manager.py` | Per-token client caching, request context via contextvars |
| `telegram_client.py` | Bot API calls, long-polling loop, message handlers |
| `response_manager.py` | `asyncio.Future` correlation for blocking tools |
| `message_store.py` | Bounded in-memory message history per chat |

## Key Patterns

- **Context propagation**: `contextvars` for per-request state, with task-scoped fallback for stateless HTTP mode
- **Multi-tenancy**: One `TelegramClient` instance per bot token, lazily created and cached
- **Blocking tools**: Create `asyncio.Future`, send message, await future resolution from incoming handler
- **Agent routing**: `agent_id` embedded in button `callback_data` for accurate reply routing
