# Deployment

## Production Server

- **Host**: `juno` (accessible via `ssh juno`)
- **URL**: `https://telegram-mcp.furkankucuk.net`
- **Path**: `~/deployments/telegram-mcp/`

## Infrastructure

- Docker container with `docker-compose.prod.yml`
- Behind Nginx Proxy Manager (SSL via Let's Encrypt)
- Connected to `proxy-net` Docker network
- Data persisted in `telegram-mcp-data` volume

## Deploy Updates

```bash
# 1. SSH into server
ssh juno

# 2. Navigate to deployment
cd ~/deployments/telegram-mcp

# 3. Pull latest changes (if using git) or copy files manually
# Option A: If git repo
git pull

# Option B: Manual sync from local (run from local machine)
# rsync -avz --exclude='.git' --exclude='__pycache__' --exclude='.env' ./ juno:~/deployments/telegram-mcp/

# 4. Rebuild and restart
docker-compose -f docker-compose.prod.yml up -d --build
```

## Quick Deploy (from local)

```bash
# Sync files and rebuild in one go
rsync -avz --exclude='.git' --exclude='__pycache__' --exclude='.env' --exclude='*.pyc' ./ juno:~/deployments/telegram-mcp/ && ssh juno "cd ~/deployments/telegram-mcp && docker-compose -f docker-compose.prod.yml up -d --build"
```

## Verify Deployment

```bash
# Check container status
ssh juno "docker ps | grep telegram-mcp"

# Check logs
ssh juno "docker logs telegram-mcp --tail 50"

# Health check
curl https://telegram-mcp.furkankucuk.net/health
```

## Environment

The `.env` file on the server contains `TELEGRAM_BOT_TOKEN` for shared bot mode (`@mcp_connector_bot`).
