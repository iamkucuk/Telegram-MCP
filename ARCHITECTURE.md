# Architecture

## Overview

Multi-tenant, multi-agent MCP server bridging AI agents with Telegram users.

**Key Features**:
- Multiple bots via `X-Telegram-Token` header
- Multiple agents per bot via `agent_id` parameter
- Blocking operations with smart reply routing
- Self-healing with prevention & recovery mechanics

---

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              AI AGENT (Cursor, Claude, etc.)                     │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────────────────┐    │
│  │                         MCP Client (stdio)                               │    │
│  │                     pip install telegram-mcp                             │    │
│  │                                                                          │    │
│  │   interact("Hello!", wait_for_reply=True)                               │    │
│  └──────────────────────────────┬───────────────────────────────────────────┘    │
└─────────────────────────────────┼────────────────────────────────────────────────┘
                                  │
                                  │ HTTPS (REST API)
                                  ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                        TELEGRAM MCP SERVER (Juno)                                │
│                    https://telegram-mcp.furkankucuk.net                          │
│                                                                                  │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐         │
│  │  Starlette   │  │  Response    │  │  Telegram    │  │  Message     │         │
│  │  HTTP Server │  │  Manager     │  │  Client      │  │  Store       │         │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘         │
│                                                                                  │
└─────────────────────────────────┬────────────────────────────────────────────────┘
                                  │
                                  │ HTTPS (Telegram Bot API)
                                  ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           TELEGRAM SERVERS                                       │
│                                                                                  │
│                    ┌─────────────────────────────────┐                          │
│                    │         Bot: @YourBot           │                          │
│                    └─────────────────────────────────┘                          │
│                                                                                  │
└─────────────────────────────────┬────────────────────────────────────────────────┘
                                  │
                                  │ Mobile Push / Web
                                  ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              USER'S TELEGRAM APP                                 │
│                                                                                  │
│                         📱 Receives messages                                     │
│                         ✍️  Sends replies                                        │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## Server Components

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              TELEGRAM MCP SERVER                                 │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────────────────┐    │
│  │                         STARLETTE HTTP SERVER                            │    │
│  │                                                                          │    │
│  │   Routes:                                                                │    │
│  │   ├── GET  /health          → Health check + pending count              │    │
│  │   ├── GET  /stats           → Analytics                                 │    │
│  │   ├── GET  /debug/cleanup   → Manual cleanup trigger                    │    │
│  │   ├── POST /api/interact    → Send message (REST API)                   │    │
│  │   ├── GET  /api/poll        → Poll for reply (REST API)                 │    │
│  │   ├── GET  /api/messages    → Get history (REST API)                    │    │
│  │   └── *    /mcp/*           → MCP Streaming HTTP (direct connection)    │    │
│  └─────────────────────────────────────────────────────────────────────────┘    │
│                                        │                                         │
│                    ┌───────────────────┼───────────────────┐                    │
│                    ▼                   ▼                   ▼                    │
│  ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐    │
│  │  TelegramClientManager│ │  ResponseManager     │ │  MessageStore        │    │
│  │                       │ │                      │ │                      │    │
│  │  • Manages bot clients│ │  • Pending requests  │ │  • Message history   │    │
│  │  • Periodic cleanup   │ │  • Future resolution │ │  • Per-chat storage  │    │
│  │  • Multi-tenant       │ │  • TTL & recovery    │ │  • Max 100 per chat  │    │
│  └───────────┬───────────┘ └──────────┬───────────┘ └──────────────────────┘    │
│              │                        │                                          │
│              ▼                        │                                          │
│  ┌──────────────────────┐            │                                          │
│  │  TelegramClient      │◄───────────┘                                          │
│  │                      │                                                        │
│  │  • python-telegram-bot                                                        │
│  │  • Long polling loop │                                                        │
│  │  • Message handlers  │                                                        │
│  └──────────────────────┘                                                        │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## Message Flow: wait_for_reply=True

```
┌──────────┐     ┌──────────┐      ┌──────────┐      ┌──────────┐      ┌──────────┐
│  MCP     │     │  Server  │      │ Response │      │ Telegram │      │   User   │
│  Client  │     │  /api/*  │      │ Manager  │      │  Client  │      │          │
└────┬─────┘     └────┬─────┘      └────┬─────┘      └────┬─────┘      └────┬─────┘
     │                │                 │                 │                 │
     │ POST /api/interact               │                 │                 │
     │ {message, wait_for_reply=true}   │                 │                 │
     │───────────────>│                 │                 │                 │
     │                │                 │                 │                 │
     │                │ create_pending()│                 │                 │
     │                │────────────────>│                 │                 │
     │                │                 │                 │                 │
     │                │   request_id    │ Creates:        │                 │
     │                │<────────────────│ • PendingRequest│                 │
     │                │                 │ • asyncio.Future│                 │
     │                │                 │ • Adds to queue │                 │
     │                │                 │                 │                 │
     │                │ send_message()  │                 │                 │
     │                │────────────────────────────────-->│                 │
     │                │                 │                 │                 │
     │                │                 │                 │ sendMessage API │
     │                │                 │                 │────────────────>│
     │                │                 │                 │                 │
     │ {status: pending, request_id}    │                 │    📨 Message   │
     │<───────────────│                 │                 │                 │
     │                │                 │                 │                 │
     ▼                                                                      │
   POLLING LOOP                                                             │
     │                │                 │                 │                 │
     │ GET /api/poll?request_id=xxx     │                 │                 │
     │───────────────>│                 │                 │                 │
     │                │                 │                 │                 │
     │                │ Check future    │                 │                 │
     │                │────────────────>│                 │                 │
     │                │                 │                 │                 │
     │                │  pending (not done)               │                 │
     │<───────────────│                 │                 │                 │
     │                │                 │                 │                 │
     │ (wait 5 sec)   │                 │                 │     ✍️ Reply    │
     │                │                 │                 │<────────────────│
     │                │                 │                 │                 │
     │                │                 │ getUpdates      │                 │
     │                │                 │<────────────────│                 │
     │                │                 │                 │                 │
     │                │     resolve()   │                 │                 │
     │                │<────────────────│ Sets result on  │                 │
     │                │                 │ future          │                 │
     │                │                 │                 │                 │
     │ GET /api/poll (next iteration)   │                 │                 │
     │───────────────>│                 │                 │                 │
     │                │                 │                 │                 │
     │ {status: completed, reply: "..."}│                 │                 │
     │<───────────────│                 │                 │                 │
     │                │                 │                 │                 │
     ▼                                                                      │
   DONE                                                                     │
```

---

## Response Manager Data Structures

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              RESPONSE MANAGER                                    │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────────────────┐    │
│  │                         _pending: dict[str, PendingRequest]              │    │
│  │                                                                          │    │
│  │   "uuid-1234" ──────> PendingRequest(                                   │    │
│  │                          request_id="uuid-1234",                        │    │
│  │                          chat_id=1567766518,                            │    │
│  │                          agent_id="default",                            │    │
│  │                          future=<asyncio.Future>,                       │    │
│  │                          message_id=867,                                │    │
│  │                          created_at=1736671234.5   ◄── For TTL          │    │
│  │                       )                                                 │    │
│  │                                                                          │    │
│  │   "uuid-5678" ──────> PendingRequest(...)                               │    │
│  └─────────────────────────────────────────────────────────────────────────┘    │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────────────────┐    │
│  │              _chat_agent_pending: dict[(chat_id, agent_id), [req_ids]]   │    │
│  │                                                                          │    │
│  │   (1567766518, "default") ──────> ["uuid-1234", "uuid-5678"]            │    │
│  │   (9876543210, "bot-a")   ──────> ["uuid-9999"]                         │    │
│  │                                                                          │    │
│  │   Purpose: FIFO queue per chat/agent for message routing                │    │
│  └─────────────────────────────────────────────────────────────────────────┘    │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────────────────┐    │
│  │              _message_to_agent: dict[(chat_id, msg_id), agent_id]        │    │
│  │                                                                          │    │
│  │   (1567766518, 867) ──────> "default"                                   │    │
│  │                                                                          │    │
│  │   Purpose: Route reply-to messages to correct agent                     │    │
│  └─────────────────────────────────────────────────────────────────────────┘    │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## Prevention & Recovery Mechanics

### Prevention (Stop issues before they happen)

| Mechanism | Description | Interval |
|-----------|-------------|----------|
| **TTL on pending requests** | Each request has `created_at` timestamp, expires after 1 hour | Immediate |
| **Periodic cleanup task** | Background task cleans expired/orphaned entries | Every 5 minutes |
| **Proactive cleanup on create** | Before creating new pending request, cleans stale entries for same chat/agent | On every new request |

### Recovery (Self-heal when issues occur)

| Location | Recovery Action |
|----------|----------------|
| `get_pending()` | Checks expiration, cleans up and returns `None` if expired |
| `get_pending_agent_ids()` | Filters out orphaned, expired, and completed entries |
| `has_pending()` | Only returns `True` if there's a valid (non-stale) pending request |
| `resolve()` | Self-healing with up to 10 retries: cleans up orphaned entries, expired requests, completed futures, then retries |

### Flow Diagram

```
                           ┌─────────────────────────────────────────┐
                           │           PREVENTION LAYER              │
                           │                                         │
                           │  ┌───────────────────────────────────┐  │
                           │  │    Periodic Cleanup Task          │  │
                           │  │    (Every 5 minutes)              │  │
                           │  │                                   │  │
                           │  │  • cleanup_expired()              │  │
                           │  │  • _cleanup_orphaned_entries()    │  │
                           │  └───────────────────────────────────┘  │
                           │                                         │
                           │  ┌───────────────────────────────────┐  │
                           │  │    On create_pending()            │  │
                           │  │                                   │  │
                           │  │  • _cleanup_stale_for_key()       │  │
                           │  │    before adding new request      │  │
                           │  └───────────────────────────────────┘  │
                           │                                         │
                           │  ┌───────────────────────────────────┐  │
                           │  │    TTL on Each Request            │  │
                           │  │                                   │  │
                           │  │  • created_at timestamp           │  │
                           │  │  • Default: 1 hour expiry         │  │
                           │  └───────────────────────────────────┘  │
                           └─────────────────────────────────────────┘
                                              │
                                              ▼
                           ┌─────────────────────────────────────────┐
                           │            RECOVERY LAYER               │
                           │     (Self-healing at runtime)           │
                           │                                         │
┌──────────────────────────┴──────────────────────────────────────────┴──────────┐
│                                                                                 │
│   get_pending()            resolve()                  get_pending_agent_ids()  │
│   ┌─────────────┐          ┌─────────────────────┐    ┌─────────────────────┐  │
│   │ Is expired? │          │ Max 10 retries      │    │ Filter out:         │  │
│   │     ↓       │          │                     │    │ • Orphaned          │  │
│   │ Yes → Clean │          │ Check Case 1:       │    │ • Expired           │  │
│   │       & nil │          │ Orphaned? → Clean   │    │ • Completed         │  │
│   │             │          │ & retry             │    │                     │  │
│   │ No → Return │          │                     │    │ Return only valid   │  │
│   │     pending │          │ Check Case 2:       │    │ agent IDs           │  │
│   └─────────────┘          │ Expired? → Clean    │    └─────────────────────┘  │
│                            │ & retry             │                              │
│                            │                     │                              │
│                            │ Check Case 3:       │                              │
│                            │ Done? → Clean       │                              │
│                            │ & retry             │                              │
│                            │                     │                              │
│                            │ Normal: Set result  │                              │
│                            └─────────────────────┘                              │
│                                                                                 │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### Recovery Cases Handled

1. **Orphaned entries** - Request ID in queue but not in `_pending` dict
   - *Recovery*: Remove from queue, retry

2. **Expired requests** - Older than TTL (1 hour)
   - *Recovery*: Set `TimeoutError` on future, cleanup, retry

3. **Completed but not cleaned** - Future already done but request still in structures
   - *Recovery*: Cleanup, retry

4. **Max retries protection** - Prevents infinite loops in case of severe corruption
   - *Recovery*: Stop after 10 retries, log error

---

## Multi-Agent Reply Routing

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           TELEGRAM CHAT (User's View)                            │
│                                                                                  │
│   ┌─────────────────────────────────────────────────────────────────────────┐   │
│   │  • agent-a                                                               │   │
│   │                                                                          │   │
│   │  What color do you prefer?                                              │   │
│   │  [Red] [Blue] [Green]                                       ←── msg 100 │   │
│   └─────────────────────────────────────────────────────────────────────────┘   │
│                                                                                  │
│   ┌─────────────────────────────────────────────────────────────────────────┐   │
│   │  • agent-b                                                               │   │
│   │                                                                          │   │
│   │  Should I continue with the task?                                       │   │
│   │  [Yes] [No]                                                 ←── msg 101 │   │
│   └─────────────────────────────────────────────────────────────────────────┘   │
│                                                                                  │
│   ⚠️ Multiple agents are waiting for your response.                            │
│   Please **reply to the specific message** you want to respond to.              │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘

                                      │
                                      ▼

┌─────────────────────────────────────────────────────────────────────────────────┐
│                              ROUTING LOGIC                                       │
│                                                                                  │
│   Incoming Message                                                               │
│        │                                                                         │
│        ▼                                                                         │
│   ┌─────────────────┐                                                           │
│   │ Has reply_to?   │                                                           │
│   └────────┬────────┘                                                           │
│            │                                                                     │
│    ┌───────┴───────┐                                                            │
│    │               │                                                             │
│   YES             NO                                                             │
│    │               │                                                             │
│    ▼               ▼                                                             │
│ ┌──────────────┐ ┌──────────────────────┐                                       │
│ │ Look up      │ │ Count pending agents │                                       │
│ │ agent from   │ └──────────┬───────────┘                                       │
│ │ _message_to_ │            │                                                    │
│ │ agent map    │     ┌──────┴──────┐                                            │
│ └──────┬───────┘     │             │                                             │
│        │          1 agent     >1 agents                                          │
│        ▼             │             │                                             │
│ ┌──────────────┐     ▼             ▼                                            │
│ │ Route to     │ ┌──────────┐ ┌────────────────┐                                │
│ │ that agent   │ │ Route to │ │ Send warning:  │                                │
│ └──────────────┘ │ that one │ │ "Reply to      │                                │
│                  │ agent    │ │ specific msg"  │                                │
│                  └──────────┘ └────────────────┘                                │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## Button Callback Flow

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                            BUTTON CALLBACK FLOW                                   │
│                                                                                   │
│   SENDING                                                                         │
│   ────────                                                                        │
│   interact("Choose?", choices=["Yes", "No"])                                     │
│                                                                                   │
│        │                                                                          │
│        ▼                                                                          │
│   ┌─────────────────────────────────────────────────────────────────────────┐    │
│   │  Create buttons with agent_id embedded:                                  │    │
│   │                                                                          │    │
│   │  callback_data = "default:0"  ──→  Button text: "Yes"                   │    │
│   │  callback_data = "default:1"  ──→  Button text: "No"                    │    │
│   │                                                                          │    │
│   │  Format: "{agent_id}:{choice_index}"                                    │    │
│   └─────────────────────────────────────────────────────────────────────────┘    │
│                                                                                   │
│   RECEIVING                                                                       │
│   ─────────                                                                       │
│   User clicks button                                                              │
│                                                                                   │
│        │                                                                          │
│        ▼                                                                          │
│   ┌─────────────────────────────────────────────────────────────────────────┐    │
│   │  callback_data = "default:0"                                             │    │
│   │                                                                          │    │
│   │  Split: agent_id = "default", choice_index = "0"                        │    │
│   │                                                                          │    │
│   │  resolve(chat_id, "0", agent_id="default")                              │    │
│   │                                                                          │    │
│   │  Map back: choices[0] = "Yes"                                           │    │
│   │                                                                          │    │
│   │  Return to client: reply = "Yes"                                        │    │
│   └─────────────────────────────────────────────────────────────────────────┘    │
│                                                                                   │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## Two Transport Modes

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              TRANSPORT MODES                                     │
│                                                                                  │
│   ┌─────────────────────────────────────────────────────────────────────────┐   │
│   │                     MODE 1: PyPI Client (REST API)                       │   │
│   │                     pip install telegram-mcp                             │   │
│   │                                                                          │   │
│   │   AI Agent                                                                │   │
│   │      │                                                                   │   │
│   │      │ stdio (MCP protocol)                                             │   │
│   │      ▼                                                                   │   │
│   │   ┌────────────────┐                                                    │   │
│   │   │ telegram-mcp   │ ───── POST /api/interact ────▶ ┌─────────────────┐ │   │
│   │   │ (local process)│                                │   MCP Server     │ │   │
│   │   │                │ ◀──── GET  /api/poll ───────── │   (Juno)        │ │   │
│   │   └────────────────┘                                └─────────────────┘ │   │
│   │                                                                          │   │
│   │   Pros: Simple setup, no token in client config                         │   │
│   │   Cons: Polling latency (~5 sec)                                        │   │
│   └─────────────────────────────────────────────────────────────────────────┘   │
│                                                                                  │
│   ┌─────────────────────────────────────────────────────────────────────────┐   │
│   │                     MODE 2: Direct MCP (Streaming HTTP)                  │   │
│   │                     MCP client connects to /mcp                          │   │
│   │                                                                          │   │
│   │   AI Agent (Cursor, Windsurf, etc.)                                     │   │
│   │      │                                                                   │   │
│   │      │ HTTPS (MCP Streaming HTTP)                                       │   │
│   │      ▼                                                                   │   │
│   │   ┌─────────────────────────────────────────────────────────────────┐   │   │
│   │   │                    MCP Server (Juno)                             │   │   │
│   │   │                    /mcp endpoint                                 │   │   │
│   │   │                                                                  │   │   │
│   │   │   Bidirectional streaming, low latency                          │   │   │
│   │   └─────────────────────────────────────────────────────────────────┘   │   │
│   │                                                                          │   │
│   │   Pros: Real-time, no polling                                           │   │
│   │   Cons: Requires client to support MCP streaming HTTP                   │   │
│   └─────────────────────────────────────────────────────────────────────────┘   │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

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

### 5. Multi-Agent Reply Routing

**Pattern**: `agent_id` in pending requests + embedded in button callbacks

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

---

## File Structure

```
telegram-mcp/
├── client/                       # PyPI package "telegram-mcp"
│   ├── pyproject.toml
│   ├── README.md
│   └── telegram_mcp/
│       └── __init__.py           # ~220 lines, REST API client
│
├── server/                       # Backend (deployed on Juno)
│   ├── telegram_mcp/
│   │   ├── __init__.py           # Package exports
│   │   ├── __main__.py           # Entry point, middleware, routes
│   │   ├── server.py             # FastMCP tools definitions
│   │   ├── client_manager.py     # Multi-tenant client management + cleanup task
│   │   ├── telegram_client.py    # Telegram API wrapper + polling
│   │   ├── response_manager.py   # Pending request tracking + TTL/recovery
│   │   ├── message_store.py      # Chat history per bot
│   │   └── analytics.py          # Usage tracking
│   │
│   ├── landing/                  # Landing page HTML
│   ├── Dockerfile
│   ├── docker-compose.prod.yml
│   └── pyproject.toml
│
├── ARCHITECTURE.md               # This file
└── README.md                     # User-facing documentation
```

---

## HTTP Endpoints

| Path | Method | Description |
|------|--------|-------------|
| `/` | GET | Landing page |
| `/health` | GET | Health check with pending request count |
| `/stats` | GET | Analytics stats |
| `/debug/cleanup` | GET/POST | Manual cleanup trigger |
| `/api/interact` | POST | Send message (REST API for PyPI client) |
| `/api/poll` | GET | Poll for reply (REST API for PyPI client) |
| `/api/messages` | GET | Get message history |
| `/mcp` | * | MCP Streaming HTTP endpoint |

---

## Configuration

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | Yes | Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | No | Default chat ID (for stdio mode) |

### HTTP Headers

| Header | Required | Description |
|--------|----------|-------------|
| `X-Telegram-Token` | No* | Bot token (for multi-tenant mode) |
| `X-Chat-Id` | Yes | User's Telegram chat ID |
| `X-Agent-Id` | No | Agent identifier (default: "default") |

*Not required if server has `TELEGRAM_BOT_TOKEN` env var set.

---

## Error Handling

| Scenario | Handling |
|----------|----------|
| Telegram API timeout | Raise error with descriptive message |
| Request timeout | Return timeout error after TTL (1 hour) |
| Invalid chat_id | Return error (no silent failures) |
| Bot not started by user | Return instruction to start bot first |
| Orphaned pending request | Auto-cleanup, retry resolution |
| Expired pending request | Set TimeoutError on future, cleanup |

---

## Security Considerations

1. **Shared Bot Mode**: Server holds bot token, users only provide chat ID
2. **Multi-Tenant Mode**: Users provide their own bot token via header
3. **DNS Rebinding Protection**: Disabled for reverse proxy compatibility
4. **No Token Exposure**: Bot token never returned in tool responses
5. **Task Isolation**: Headers stored per-task to prevent cross-request leakage
6. **TTL Expiration**: Pending requests auto-expire to prevent resource leaks

---

## Monitoring & Debugging

### Health Check

```bash
curl https://telegram-mcp.furkankucuk.net/health
# {"status": "healthy", "service": "telegram-mcp-server", "pending_requests": 0}
```

### Manual Cleanup

```bash
curl https://telegram-mcp.furkankucuk.net/debug/cleanup
# {"cleaned": 0, "status": "ok"}
```

### Log Messages

| Log Prefix | Meaning |
|------------|---------|
| `Recovery:` | Self-healing action taken |
| `Cleanup:` | Periodic or manual cleanup stats |
| `Expired pending request:` | Request removed due to TTL |
