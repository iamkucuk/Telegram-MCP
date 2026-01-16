# Project: Telegram MCP

Monorepo for telegram-mcp - lets AI agents communicate with users via Telegram.

## Repository URLs

- **Main Repo**: https://github.com/iamkucuk/Telegram-MCP
- **GitHub Pages**: https://iamkucuk.github.io/Telegram-MCP/
- **Juno Landing**: https://telegram-mcp.furkankucuk.net
- **Feedback/Issues**: https://github.com/iamkucuk/Telegram-MCP-Feedback
- **PyPI**: https://pypi.org/project/telegram-mcp/

## Architecture

```
MCP Client (Antigravity) ←stdio→ telegram-mcp (pip) ←HTTPS→ API Server (Juno) → Telegram API
```

- **client/** - Thin stdio client (PyPI: telegram-mcp)
- **server/** - Backend API (deployed on Juno)
- **gh-pages branch** - Landing page for GitHub Pages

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

- **Server**: Juno (45.152.161.163), container: telegram-mcp-server, port 8000
- **Domain**: telegram-mcp.furkankucuk.net (Nginx Proxy Manager)
- **GitHub Pages**: gh-pages branch → iamkucuk.github.io/Telegram-MCP/
- **PyPI**: https://pypi.org/project/telegram-mcp/

## When Modifying

1. **Client changes**: Edit `client/telegram_mcp/__init__.py`, bump version in `client/pyproject.toml`
2. **Server changes**: Edit `server/telegram_mcp/`, then rsync + docker rebuild
3. **Landing page**: Update `server/landing/index.html`, rsync to Juno, AND update gh-pages branch
4. **New API endpoint**: Add handler in `server/telegram_mcp/__main__.py`, add tool in `client/telegram_mcp/__init__.py`

## Key Design Decisions

- stdio transport (no HTTP session conflicts)
- Polling for wait_for_reply (avoids Nginx 60s timeout)
- Thin client (no bot token locally, just httpx)
- Base64 file upload for local files
- Server-side file_id → URL resolution for media

## Media Support

**Sending:**
- `media_url`: Send from remote URL
- `media_path`: Send local file (base64 encoded, auto-deleted after send)
- Auto-detect media_type from file extension

**Receiving:**
- Photos, videos, audio, voice notes, documents
- Reply includes: `{text, media: {type, file_id, url}}`
- URL is resolved server-side via Telegram API
