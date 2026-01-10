# Project: Telegram MCP

Monorepo for telegram-mcp - lets AI agents communicate with users via Telegram.

## Architecture

```
MCP Client (Antigravity) ←stdio→ telegram-mcp (pip) ←HTTPS→ API Server (Juno) → Telegram API
```

- **client/** - Thin stdio client (PyPI: telegram-mcp)
- **server/** - Backend API (deployed on Juno)

## Code Style

- Python 3.10+
- Use async/await for all I/O
- Type hints required
- Follow existing patterns in codebase

## Common Commands

- `pip install -e client/` - Install client locally
- `cd client && python -m build && twine upload dist/*` - Publish to PyPI
- `rsync -avz server/ juno:/home/furkan/deployments/telegram-mcp/` - Deploy server
- `ssh juno "docker logs telegram-mcp --tail 50"` - Check server logs

## Deployment

- **Server**: Juno (45.152.161.163), container: telegram-mcp, port 8000
- **Domain**: telegram-mcp.furkankucuk.net (Nginx Proxy Manager)
- **PyPI**: https://pypi.org/project/telegram-mcp/

## When Modifying

1. **Client changes**: Edit `client/telegram_mcp/__init__.py`, bump version in `client/pyproject.toml`
2. **Server changes**: Edit `server/telegram_mcp/`, then rsync + docker rebuild
3. **New API endpoint**: Add handler in `server/telegram_mcp/__main__.py`, add tool in `client/telegram_mcp/__init__.py`

## Key Design Decisions

- stdio transport (no HTTP session conflicts)
- Polling for wait_for_reply (avoids Nginx 60s timeout)
- Thin client (no bot token locally, just httpx)
