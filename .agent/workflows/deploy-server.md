---
description: Deploy server changes to Juno
---

# Deploy Server (TypeScript)

This workflow deploys the TypeScript server to Juno.

**Important:** The server must be on `proxy-net` network for Nginx Proxy Manager to reach it.

## Steps

// turbo-all

1. Build TypeScript locally:
```bash
cd /Users/furkan/Documents/projects/telegram_for_any_agent_mcp/server-ts && npm run build
```

2. Sync server files to Juno (excludes node_modules):
```bash
cd /Users/furkan/Documents/projects/telegram_for_any_agent_mcp
rsync -avz --exclude 'node_modules' --exclude '.git' server-ts/ juno:/home/furkan/deployments/telegram-mcp-ts/
```

3. Rebuild and restart the container:
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp-ts && docker compose -f docker-compose.prod.yml up -d --build"
```

4. Verify deployment:
```bash
ssh juno "docker logs telegram-mcp --tail 10"
```

5. Test health endpoint:
```bash
curl -s https://telegram-mcp.furkankucuk.net/health
```

## Network Troubleshooting

If you get 502 Bad Gateway, verify the container is on the correct network:
```bash
ssh juno "docker inspect telegram-mcp --format '{{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}'"
ssh juno "docker inspect nginx-proxy-manager --format '{{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}'"
```

Both should show the same network ID (proxy-net).
