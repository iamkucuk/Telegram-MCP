# Tech Stack

## Language & Runtime

- Python 3.10+ (3.12 in Docker)
- Async-first architecture using `asyncio`

## Core Dependencies

- `mcp>=1.8.0` - Model Context Protocol SDK (FastMCP)
- `python-telegram-bot>=21.0` - Telegram Bot API wrapper
- `uvicorn>=0.30.0` - ASGI server
- `python-dotenv>=1.0.0` - Environment variable loading
- `starlette` - HTTP middleware and routing (via FastMCP)

## Build System

- **hatchling** - Build backend
- **pyproject.toml** - Project configuration (PEP 517/518)

## Common Commands

```bash
# Install in development mode
pip install -e .

# Install with dev dependencies
pip install -e ".[dev]"

# Run server (stdio transport)
python -m telegram_mcp

# Run server (HTTP transport)
python -m telegram_mcp --http --port 8000

# Run with debug logging
python -m telegram_mcp --http --debug

# Run tests
python test_all.py

# Docker build
docker build -t telegram-mcp .

# Docker run
docker run -d -p 8000:8000 -e TELEGRAM_BOT_TOKEN=<token> telegram-mcp

# Docker Compose
docker-compose up -d
```

## Environment Variables

- `TELEGRAM_BOT_TOKEN` - Bot token from @BotFather (required for shared bot mode)
- `TELEGRAM_CHAT_ID` - Default chat ID (optional)
- `ANALYTICS_PATH` - Path for analytics JSON file (default: `/app/data/analytics.json`)
- `REQUEST_TTL` - Sliding window timeout in seconds (default: 3600 = 1 hour, refreshed on each poll)

## HTTP Headers

- `X-Telegram-Token` - Bot token (required in multi-tenant mode)
- `X-Chat-Id` - User's Telegram chat ID (required)
- `X-Agent-Id` - Agent identifier (optional, defaults to "default")
