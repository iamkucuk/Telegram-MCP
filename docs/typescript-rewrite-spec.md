# Telegram MCP Server - TypeScript Rewrite Specification

This document specifies the complete functionality of the Python server that must be replicated in TypeScript.

## Table of Contents
1. [Architecture Overview](#architecture-overview)
2. [Dependencies & Equivalents](#dependencies--equivalents)
3. [API Endpoints](#api-endpoints)
4. [Core Modules](#core-modules)
5. [Telegram Bot Features](#telegram-bot-features)
6. [MCP Integration](#mcp-integration)
7. [State Management](#state-management)
8. [Error Handling](#error-handling)
9. [Testing Checklist](#testing-checklist)

---

## Architecture Overview

```
                                    ┌─────────────────────────────────────────┐
                                    │         Telegram MCP Server             │
┌──────────────┐    HTTP/HTTPS      │                                         │
│ MCP Client   │◄──────────────────►│  ┌─────────────────────────────────┐   │
│ (Antigravity │                    │  │  Starlette ASGI App             │   │
│  Cursor,etc) │                    │  │  - /api/interact                │   │
└──────────────┘                    │  │  - /api/poll                    │   │
                                    │  │  - /api/messages                │   │
                                    │  │  - /health, /stats, /metrics    │   │
                                    │  └─────────────────────────────────┘   │
                                    │                    │                    │
                                    │  ┌─────────────────▼─────────────────┐ │
                                    │  │       MCP Server (FastMCP)        │ │
                                    │  │  - interact() tool                │ │
                                    │  │  - get_messages() tool            │ │
                                    │  └─────────────────────────────────┬─┘ │
                                    │                    │               │   │
                                    │  ┌─────────────────▼───────────────▼─┐ │
                                    │  │        TelegramClient             │ │
                                    │  │  - Send messages                  │ │
                                    │  │  - Long-polling listener          │ │
                                    │  │  - Media handling                 │ │
                                    │  └───────────────────────────────────┘ │
                                    └─────────────────────────────────────────┘
                                                         │
                                                         ▼
                                              ┌─────────────────────┐
                                              │   Telegram API      │
                                              └─────────────────────┘
```

---

## Dependencies & Equivalents

| Python Package | TypeScript Equivalent |
|----------------|----------------------|
| `starlette` | `express` or `fastify` |
| `uvicorn` | Built-in or `tsx` |
| `python-telegram-bot` | `telegraf` or `grammy` |
| `mcp` | `@modelcontextprotocol/sdk` |
| `prometheus-client` | `prom-client` |
| `telegramify-markdown` | `telegramify-markdown` (npm) |
| `python-dotenv` | `dotenv` |
| `asyncio` | Native Promises/async |
| `httpx` | `axios` or `fetch` |

---

## API Endpoints

### 1. `GET /health`
**Purpose:** Health check for load balancers
**Response:**
```json
{
  "status": "healthy",
  "service": "telegram-mcp-server",
  "pending_requests": 0
}
```

### 2. `GET /stats` (Internal only)
**Purpose:** Analytics stats
**Access:** Only from Docker internal network (no X-Forwarded-For)
**Response:**
```json
{
  "unique_users": 1,
  "total_requests": 2392,
  "tool_usage": {},
  "users_by_activity": [...]
}
```

### 3. `GET /metrics` (Internal only)
**Purpose:** Prometheus metrics scraping
**Access:** Only from Docker internal network
**Response:** Prometheus text format

### 4. `POST /api/interact`
**Purpose:** Send messages/media via Telegram
**Headers:**
- `X-Chat-Id` (required): Telegram chat ID
- `X-Agent-Name` (optional): Project name
- `X-Session-Name` (optional): Session context

**Body:**
```json
{
  "message": "Hello!",
  "wait_for_reply": false,
  "choices": ["Option A", "Option B"],
  "media_type": "photo",
  "media_url": "https://...",
  "media_path": "/local/path.jpg"
}
```

**Response (wait_for_reply=false):**
```json
{
  "reply": null,
  "message_id": 123
}
```

**Response (wait_for_reply=true):**
```json
{
  "request_id": "uuid",
  "message_id": 123
}
```

### 5. `GET /api/poll?request_id=xxx`
**Purpose:** Long-poll for reply
**Headers:** `X-Chat-Id`
**Timeout:** 30 seconds per request
**Responses:**
- Pending: `{"status": "pending"}`
- Completed: `{"status": "completed", "reply": "user text"}`
- Expired: `{"status": "expired", "message": "..."}`
- Cancelled: `{"status": "cancelled", "message": "..."}`

### 6. `GET /api/messages?limit=10`
**Purpose:** Get message history
**Headers:** `X-Chat-Id`
**Response:**
```json
{
  "messages": [...],
  "count": 10
}
```

### 7. `GET /debug/cleanup`
**Purpose:** Manually trigger cleanup
**Response:**
```json
{
  "cleaned": 0,
  "sessions_cleaned": 0,
  "status": "ok"
}
```

### 8. `GET /` (Landing page)
**Purpose:** Serve static landing page

---

## Core Modules

### 1. `ResponseManager`
**Purpose:** Correlate outgoing questions with incoming replies

**Key Methods:**
- `create_pending(chat_id, agent_id, project_name, session_name)` → `(request_id, Promise)`
- `set_message_id(request_id, message_id)`
- `resolve(chat_id, reply_text, agent_id)` → `boolean`
- `resolve_by_message_id(chat_id, message_id, reply_text)` → `boolean`
- `wait_for_response(request_id, timeout)` → `Promise<string>`
- `cancel(request_id, reason)`
- `cleanup_expired()` → `number`

**Key Data Structures:**
```typescript
interface PendingRequest {
  request_id: string;
  chat_id: number;
  agent_id: string;
  promise: Promise<string>;  // resolve/reject functions stored
  message_id?: number;
  created_at: number;
  project_name?: string;
  session_name?: string;
}

interface WaitingSession {
  chat_id: number;
  project_name: string;
  session_name: string;
  request_id: string;
  message_id?: number;
  created_at: number;
  last_poll: number;
}
```

**Waiting Session Methods:**
- `register_waiting_session(chat_id, project, session, request_id, message_id)`
- `refresh_waiting_session(chat_id, project, session)` → `boolean`
- `remove_waiting_session_by_request_id(request_id)`
- `get_waiting_sessions(chat_id)` → `WaitingSession[]`
- `cleanup_expired_sessions()` → `number`

**TTLs:**
- Request TTL: 1 hour (3600s), configurable via `TELEGRAM_REQUEST_TTL`
- Default timeout: 5 minutes (300s)
- Waiting session expiry: 6 minutes (360s)

### 2. `TelegramClient`
**Purpose:** Wrap Telegram Bot API

**Methods:**
- `start()` - Initialize bot, start polling
- `stop()` - Stop polling, cleanup
- `send_message(chat_id, text, reply_markup, parse_mode)` → `message_id`
- `send_photo(chat_id, photo, caption, reply_markup)` → `message_id`
- `send_video(chat_id, video, caption, reply_markup)` → `message_id`
- `send_audio(chat_id, audio, caption, reply_markup)` → `message_id`
- `send_document(chat_id, document, caption, reply_markup)` → `message_id`
- `get_bot_info()` → `Bot info`
- `get_active_chats()` → `Chat[]`

**Event Handlers:**
- `/start` command → Welcome message with chat ID and config JSON
- `/waiting` command → List waiting AI agents
- Text message → Route to ResponseManager or store
- Button callback → Route to ResponseManager
- Media message → Extract file, resolve to URL, route

**Message Routing Logic:**
1. Check if message is a reply (`reply_to_message`)
2. If reply: `resolve_by_message_id(chat_id, reply_to_message_id, text)`
3. Fallback: `get_agent_for_message()` then `resolve()`
4. Auto-match: If exactly 1 waiting session, auto-route plain text
5. If multiple sessions: Show instructions to swipe-to-reply

### 3. `ClientManager`
**Purpose:** Multi-tenant bot management

**Features:**
- One `TelegramClient` per bot token
- Context management per request
- Shared bot mode (via env `TELEGRAM_BOT_TOKEN`)

**Methods:**
- `get_or_create_client(token)` → `ClientContext`
- `shutdown_all()`
- `start_cleanup_task()` - Periodic cleanup every 5 minutes

### 4. `MessageStore`
**Purpose:** Store message history per chat

**Methods:**
- `add_incoming(chat_id, message_id, text, reply_to)`
- `add_outgoing(chat_id, message_id, text)`
- `get_messages(chat_id, limit)` → `Message[]`
- `cleanup_old(max_age)` - Remove messages older than X

### 5. `Analytics`
**Purpose:** Track usage stats

**Tracked:**
- Total requests per user
- First seen / last seen timestamps
- Tool usage counts

**Persistent:** Stored in JSON file at `ANALYTICS_PATH`

### 6. `Metrics`
**Purpose:** Prometheus metrics

**Metrics:**
- `telegram_mcp_requests_total` (Counter) - labels: endpoint, method, status
- `telegram_mcp_request_latency_seconds` (Histogram) - labels: endpoint
- `telegram_mcp_messages_sent_total` (Counter) - labels: type
- `telegram_mcp_messages_received_total` (Counter) - labels: type
- `telegram_mcp_active_users` (Gauge)
- `telegram_mcp_total_requests` (Gauge)
- `telegram_mcp_button_choices_total` (Counter)
- `telegram_mcp_wait_for_reply_total` (Counter) - labels: result
- `telegram_mcp_tool_usage_total` (Counter) - labels: tool

---

## Telegram Bot Features

### Commands
| Command | Description |
|---------|-------------|
| `/start` | Welcome message with chat ID and config JSON |
| `/waiting` | List AI agents waiting for reply |

### Button Handling
- Inline keyboard with callback data
- Agent ID embedded in callback: `{agent_id}:{button_index}`
- Route by message_id first, then by agent_id

### Media Support
**Sending:**
- `media_url`: Remote URL → Send directly
- `media_path`: Local file → Base64 encode, send, delete

**Receiving:**
- Photos, videos, audio, voice, documents
- Extract `file_id`, get download URL via `bot.getFile()`
- Return: `{text: caption, media: {type, file_id, url}}`

### Markdown Formatting
- Use `telegramify-markdown` to convert standard Markdown → MarkdownV2
- Fallback to plain text if conversion fails

---

## MCP Integration

### Tools
1. **interact** - Send message/media to user
   - Parameters: message, wait_for_reply, choices, media_type, media_url
   - Returns: {reply, message_id} or {request_id, message_id}

2. **get_messages** - Get conversation history
   - Parameters: limit (1-50)
   - Returns: {messages, count}

### Transport
- HTTP (Starlette/Express)
- Stdio (for CLI usage)

---

## State Management

### In-Memory State
- `_pending`: Map<request_id, PendingRequest>
- `_chat_agent_pending`: Map<(chat_id, agent_id), request_id[]>
- `_message_to_agent`: Map<(chat_id, message_id), request_id>
- `_choices`: Map<request_id, string[]>
- `_waiting_sessions`: Map<session_key, WaitingSession>

### Persistent State
- Analytics: JSON file at `ANALYTICS_PATH`

---

## Error Handling

### HTTP Errors
- 400: Missing required headers/params
- 403: Access forbidden (internal-only endpoints)
- 404: Request not found
- 500: Server error

### Telegram Errors
- Catch all telegram.error.TelegramError
- Cancel pending request on send failure
- Log and continue on handler errors

### Recovery Mechanisms
- Orphaned entry cleanup (entry in queue but not in main dict)
- Expired request cleanup (older than TTL)
- Future already done cleanup
- Max pending per key limit (10)

---

## Testing Checklist

Before removing Python server, verify:

### API Tests
- [ ] `GET /health` returns healthy
- [ ] `GET /stats` returns 403 for external, 200 for internal
- [ ] `GET /metrics` returns 403 for external, Prometheus format for internal
- [ ] `POST /api/interact` sends message without wait
- [ ] `POST /api/interact` with wait_for_reply returns request_id
- [ ] `GET /api/poll` returns pending, then completed
- [ ] `GET /api/poll` returns expired after timeout
- [ ] `GET /api/messages` returns message history
- [ ] `GET /` serves landing page

### Telegram Tests
- [ ] `/start` sends welcome message with chat ID
- [ ] `/waiting` shows waiting sessions (or "no agents")
- [ ] Text message routes to pending request (with reply-to)
- [ ] Text message auto-routes when 1 session waiting
- [ ] Multiple sessions: shows instruction to swipe
- [ ] Button click resolves pending request
- [ ] Media message resolves with file URL

### Features
- [ ] Markdown formatting renders correctly
- [ ] Button choices appear as inline keyboard
- [ ] media_url sends photo/video/audio correctly
- [ ] media_path uploads and sends local file
- [ ] Prometheus metrics are collected
- [ ] Analytics tracks unique users

### Edge Cases
- [ ] Request timeout after 5 minutes
- [ ] Session expiry after 6 minutes without poll
- [ ] Cleanup removes expired requests
- [ ] Max pending per key (10) enforced
- [ ] Orphaned entries cleaned up

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `TELEGRAM_BOT_TOKEN` | - | Shared bot token (optional) |
| `TELEGRAM_CHAT_ID` | - | Default chat ID |
| `TELEGRAM_REQUEST_TTL` | 3600 | Pending request TTL (seconds) |
| `TELEGRAM_MAX_PENDING_PER_KEY` | 10 | Max pending per chat/agent |
| `TELEGRAM_CLEANUP_ALERT_THRESHOLD` | 10 | Alert if cleanup > this |
| `ANALYTICS_PATH` | /app/data/analytics.json | Analytics file path |

---

## Files to Create (TypeScript)

```
server-ts/
├── package.json
├── tsconfig.json
├── src/
│   ├── index.ts              # Entry point
│   ├── app.ts                # Express/Fastify app
│   ├── mcp-server.ts         # MCP server with tools
│   ├── telegram-client.ts    # Telegram Bot API wrapper
│   ├── response-manager.ts   # Request/response correlation
│   ├── client-manager.ts     # Multi-tenant management
│   ├── message-store.ts      # Message history
│   ├── analytics.ts          # Usage tracking
│   ├── metrics.ts            # Prometheus metrics
│   └── utils/
│       ├── markdown.ts       # Telegram markdown conversion
│       └── types.ts          # TypeScript interfaces
├── Dockerfile
└── docker-compose.prod.yml
```

---

## Migration Steps

1. ✅ Create this specification document
2. Create TypeScript project structure
3. Implement core modules one by one
4. Write integration tests
5. Deploy TS server on different port
6. Run both servers in parallel
7. Compare responses for parity
8. Switch traffic to TS server
9. Monitor for issues
10. Decommission Python server
