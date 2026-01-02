# Architecture

## Overview

Multi-tenant, multi-agent MCP server bridging AI agents with Telegram users.

**Key Features**:
- Multiple bots via `X-Telegram-Token` header
- Multiple agents per bot via `agent_id` parameter
- Blocking operations with smart reply routing

## Design Decisions

### 1. Transport: Streamable HTTP

**Choice**: Streamable HTTP over stdio

**Rationale**:
- Production-ready for remote deployments
- Supports SSE for streaming responses
- Stateful sessions for maintaining pending response futures
- Better scalability for multi-client scenarios

### 2. Telegram Integration: Long Polling

**Choice**: Long polling over webhooks

**Rationale**:
- Simpler setup (no public URL/SSL required)
- Works behind NAT/firewalls
- Sufficient for most use cases
- Background async task alongside MCP server

### 3. Deployment Modes

**Shared Bot Mode** (recommended):
- Server sets `TELEGRAM_BOT_TOKEN` env var
- Users only need `X-Chat-Id` header
- Simpler setup for end users

**Multi-Tenant Mode**:
- Users provide `X-Telegram-Token` + `X-Chat-Id` headers
- Each user has their own bot

### 4. Header Handling in Stateless Mode

**Challenge**: FastMCP's stateless HTTP mode uses anyio tasks which don't inherit contextvars.

**Solution**: Task-scoped header storage

```
Request arrives
         ↓
Middleware extracts X-Chat-Id header
         ↓
Stores in _task_headers[task_id]
         ↓
FastMCP creates new anyio task
         ↓
Tool reads from _task_headers (keyed by task ID from contextvar)
         ↓
Request completes, headers cleaned up
```

**State per bot token**:
- `TelegramClient` - Bot API wrapper
- `ResponseManager` - Pending request tracking
- `MessageStore` - Chat history

### 5. Multi-Agent Reply Routing

**Pattern**: `agent_id` in pending requests + embedded in button callbacks

```
Agent A calls ask_yes_no(agent_id="coder")
         ↓
Buttons sent with callback_data="coder:yes" / "coder:no"
         ↓
User clicks button
         ↓
Server parses "coder:yes" → routes to Agent A
```

**Reply routing priority**:
1. Button click → parse agent_id from callback_data
2. Reply-to-message → lookup message_id → agent_id mapping
3. Plain text (1 agent) → route to single pending agent
4. Plain text (multiple) → prompt user to use reply-to

### 6. Blocking Tool Implementation

**Pattern**: `asyncio.Future` with (chat_id, agent_id) correlation

```
interact(message="...", wait_for_reply=True, agent_id="helper")
  1. Create Future, store with key (chat_id, agent_id)
  2. Send message to Telegram
  3. Store message_id → agent_id mapping
  4. await future (blocks)
  5. Return reply when resolved
```

### 7. State Management

**Per-Bot State** (in ClientManager):
- `TelegramClient` - Bot instance with polling loop
- `ResponseManager` - Tracks pending requests by (chat_id, agent_id)
- `MessageStore` - Chat history

**Per-Request State** (in contextvar):
- `ClientContext` - token, chat_id, agent_id, client refs

**Thread Safety**: Single asyncio event loop, no locks needed

## Component Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                         MCP Server                              │
│                    (FastMCP + Starlette)                        │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │                      Tools Layer                          │  │
│  │  ┌─────────────┐ ┌─────────────┐ ┌─────────────────────┐  │  │
│  │  │  interact   │ │  interact   │ │    get_messages     │  │  │
│  │  │ (fire-forget) │ │ (blocking)  │ │    (non-block)      │  │  │
│  │  └─────────────┘ └─────────────┘ └─────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────┘  │
│                              │                                  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │                   Telegram Bridge                         │  │
│  │  - TelegramClient: API wrapper                            │  │
│  │  - ResponseManager: Future correlation                    │  │
│  │  - MessageStore: History management                       │  │
│  └───────────────────────────────────────────────────────────┘  │
│                              │                                  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │              Background Telegram Listener                 │  │
│  │  - Long polling loop                                      │  │
│  │  - Message routing to ResponseManager                     │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    ┌─────────────────┐
                    │  Telegram API   │
                    └─────────────────┘
```

## File Structure

```
telegram_mcp/
├── __init__.py          # Package exports
├── __main__.py          # Entry point, middleware, lifespan
├── server.py            # FastMCP tools definitions
├── client_manager.py    # Multi-tenant client management
├── telegram_client.py   # Telegram API wrapper + polling
├── response_manager.py  # Pending request tracking (chat_id, agent_id)
└── message_store.py     # Chat history per bot
```

## Error Handling

| Scenario | Handling |
|----------|----------|
| Telegram API timeout | Raise McpError with descriptive message |
| ask_user timeout | Return timeout error after configurable duration |
| Invalid chat_id | Return error (no silent failures) |
| Bot not started by user | Return instruction to start bot first |

## Security Considerations

1. **Shared Bot Mode**: Server holds bot token, users only provide chat ID
2. **Multi-Tenant Mode**: Users provide their own bot token via header
3. **DNS Rebinding Protection**: Disabled for reverse proxy compatibility
4. **No Token Exposure**: Bot token never returned in tool responses
5. **Task Isolation**: Headers stored per-task to prevent cross-request leakage

## HTTP Headers

| Header | Required | Description |
|--------|----------|-------------|
| `X-Telegram-Token` | No* | Bot token (required in multi-tenant mode) |
| `X-Chat-Id` | Yes | User's Telegram chat ID |

*Not required if server has `TELEGRAM_BOT_TOKEN` env var set (shared bot mode).

## Endpoints

| Path | Method | Description |
|------|--------|-------------|
| `/mcp` | POST | MCP JSON-RPC endpoint |
| `/health` | GET | Health check (returns `{"status": "healthy"}`) |
