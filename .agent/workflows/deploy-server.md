---
description: Deploy server changes to Juno
---

# Deploy Server

This workflow deploys the server to Juno.

## Steps

1. Sync server files to Juno:
```bash
cd /Users/furkan/Documents/projects/telegram_for_any_agent_mcp/server
rsync -avz --exclude='__pycache__' --exclude='.venv' --exclude='*.pyc' . juno:/home/furkan/deployments/telegram-mcp/
```

2. Rebuild and restart the container:
```bash
ssh juno "cd /home/furkan/deployments/telegram-mcp && docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d"
```

3. Verify deployment:
```bash
ssh juno "docker logs telegram-mcp --tail 10"
```

4. Test health endpoint:
```bash
curl -s https://telegram-mcp.furkankucuk.net/health
```
