---
inclusion: manual
---

# Telegram MCP - Common Workflows

## Add New API Endpoint

When adding a new API endpoint that's exposed to both server and client:

### 1. Add endpoint handler in server (TypeScript)

Edit `server-ts/src/app.ts`:
```typescript
app.post('/api/your-endpoint', async (req, res) => {
  const chatId = req.headers['x-chat-id'] as string;
  if (!chatId) {
    return res.status(400).json({ error: 'X-Chat-Id header required' });
  }
  
  // Your logic here
  res.json({ result: '...' });
});
```

### 2. Add the tool in client

Edit `client/telegram_mcp/__init__.py`:
```python
@mcp.tool()
async def your_tool() -> dict:
    """Tool description for the agent."""
    if not CHAT_ID:
        raise RuntimeError("TELEGRAM_CHAT_ID environment variable required")
    
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{SERVER_URL}/api/your-endpoint",
            headers={"X-Chat-Id": CHAT_ID},
            json={"param": "value"}
        )
        if response.status_code != 200:
            raise RuntimeError(f"Server error: {response.text}")
        return response.json()
```

### 3. Update documentation
- Add to `client/README.md`
- Add to root `README.md`
- Update API table in `.kiro/steering/project-overview.md`

### 4. Deploy
- Deploy server changes (see below)
- Publish client to PyPI (see below)

## Deploy Server (TypeScript)

Deploy the TypeScript server to Juno:

```bash
# 1. Build TypeScript locally
cd server-ts && npm run build

# 2. Sync files to Juno (excludes node_modules)
cd ..
rsync -avz --exclude 'node_modules' --exclude '.git' server-ts/ juno:/home/furkan/deployments/telegram-mcp-ts/

# 3. Rebuild and restart container
ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml up -d --build"

# 4. Verify deployment
ssh juno "docker logs telegram-mcp --tail 10"

# 5. Test health endpoint
curl -s https://telegram-mcp.furkankucuk.net/health
```

### Quick one-liner:
```bash
cd server-ts && npm run build && cd .. && rsync -avz --exclude 'node_modules' --exclude '.git' server-ts/ juno:/home/furkan/deployments/telegram-mcp-ts/ && ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml up -d --build"
```

### Network troubleshooting
If you get 502 Bad Gateway, verify container is on proxy-net:
```bash
ssh juno "docker inspect telegram-mcp --format '{{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}'"
ssh juno "docker inspect nginx-proxy-manager --format '{{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}'"
```

## Publish Client to PyPI

Publish a new version of the client package:

### Prerequisites
- PyPI API token configured in `~/.pypirc`
- `build` and `twine` packages installed

### Steps

```bash
# 1. Bump version in client/pyproject.toml
# Patch: 0.2.1 → 0.2.2 (bug fixes, docs)
# Minor: 0.2.1 → 0.3.0 (new features)
# Major: 0.2.1 → 1.0.0 (breaking changes)

# 2. Update client/README.md if needed

# 3. Build the package
cd client
rm -rf dist/
python -m build

# 4. Check the package
twine check dist/*

# 5. Upload to PyPI
twine upload dist/*

# 6. Verify on PyPI
# Visit: https://pypi.org/project/telegram-mcp/

# 7. Commit and push
cd ..
git add -A
git commit -m "chore: release client vX.Y.Z"
git push

# 8. Tag the release
git tag -a vX.Y.Z -m "Release vX.Y.Z"
git push origin vX.Y.Z
```

### Quick one-liner:
```bash
cd client && rm -rf dist/ && python -m build && twine check dist/* && twine upload dist/*
```

## Test Changes Locally

### Test client changes
```bash
# Install in editable mode
pip install -e client/

# Restart Kiro MCP server or reload configuration
# Then test the tool in Kiro
```

### Test server changes (TypeScript)
```bash
# Run locally
cd server-ts
npm run build
npm start

# In another terminal, test with curl
curl http://localhost:8000/health
```

### Test server changes (Python - Legacy)
```bash
# Run locally
cd server
python -m telegram_mcp --http --port 8000 --debug

# In another terminal, test with curl
curl http://localhost:8000/health
```

## Troubleshooting Deployment

### Check server status
```bash
ssh juno "docker ps | grep telegram-mcp"
```

### View logs
```bash
ssh juno "docker logs telegram-mcp --tail 50 -f"
```

### Restart server
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml restart"
```

### Rebuild from scratch
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml down && docker compose -f docker-compose.prod.yml up -d --build"
```

### Check environment variables
```bash
ssh juno "docker exec telegram-mcp env | grep TELEGRAM"
```
