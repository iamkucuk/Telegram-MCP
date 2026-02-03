# Implementation Notes - Sliding Window Timeout

## Overview

This document describes the sliding window timeout implementation for pending requests in the Telegram MCP Server.

## Problem Statement

Previously, pending requests had a fixed TTL based on creation time. This meant:
- Requests would expire after 1 hour regardless of agent activity
- Active agents waiting for user replies could timeout prematurely
- No way to distinguish between active and abandoned agents

## Solution: Sliding Window Timeout

The sliding window timeout resets the expiry timer on each poll request from the client.

### How It Works

1. **Request Creation**: When a pending request is created, both `created_at` and `last_poll` are set to the current timestamp
2. **Polling**: Client polls `/api/poll` every 5 seconds
3. **TTL Refresh**: Each poll updates `last_poll` to the current timestamp
4. **Expiry Check**: All expiry checks compare `Date.now() - last_poll` against the TTL
5. **Cleanup**: If no poll occurs for TTL duration (default 1 hour), the request expires

### Benefits

- **Indefinite Waiting**: As long as the agent keeps polling, requests never expire
- **Automatic Cleanup**: Abandoned agents (crashed, stopped) are detected and cleaned up
- **Resource Efficiency**: Prevents memory leaks from orphaned requests
- **Configurable**: TTL can be adjusted via `REQUEST_TTL` environment variable

## Implementation Details

### Modified Files

#### `server-ts/src/utils/types.ts`
- Added `last_poll: number` field to `PendingRequest` interface
- Reverted `DEFAULT_REQUEST_TTL` to 3600 seconds (1 hour)

#### `server-ts/src/response-manager.ts`
- **`createPending()`**: Initialize both `created_at` and `last_poll` with current timestamp
- **`refreshPending()`**: New method to update `last_poll` on each poll
- **`isExpired()`**: Check `last_poll` instead of `created_at`
- **`getPending()`**: Check expiry using `last_poll`
- **`resolveByMessageId()`**: Check expiry using `last_poll`
- **`resolve()`**: Check expiry using `last_poll`
- **`cleanupExpired()`**: Check expiry using `last_poll`
- **`_cleanupStaleForKey()`**: Check expiry using `last_poll`

#### `server-ts/src/app.ts`
- **`/api/poll` endpoint**: Call `refreshPending(requestId)` after validating the request

### Code Flow

```typescript
// 1. Client sends interact with wait_for_reply=True
POST /api/interact
  → createPending(chatId, agentId)
    → pending.created_at = now
    → pending.last_poll = now
  ← returns request_id

// 2. Client starts polling
GET /api/poll?request_id=xxx
  → getPending(requestId)
    → checks: now - pending.last_poll > TTL? (NO)
  → refreshPending(requestId)
    → pending.last_poll = now  // TTL RESET
  → waitForResponse(requestId, 30s)
    → timeout after 30s
  ← returns {status: 'pending'}

// 3. Client polls again (5 seconds later)
GET /api/poll?request_id=xxx
  → getPending(requestId)
    → checks: now - pending.last_poll > TTL? (NO)
  → refreshPending(requestId)
    → pending.last_poll = now  // TTL RESET AGAIN
  → waitForResponse(requestId, 30s)
    → user replies!
  ← returns {status: 'completed', reply: '...'}

// 4. If agent crashes and stops polling
// After 1 hour of no polls:
cleanupExpired()
  → checks: now - pending.last_poll > TTL? (YES)
  → pending.reject(Error('Request expired - no polling activity'))
  → cleanup(requestId)
```

### Configuration

Set the `REQUEST_TTL` environment variable (in seconds):

```bash
# 1 hour (default)
REQUEST_TTL=3600

# 2 hours
REQUEST_TTL=7200

# 30 minutes
REQUEST_TTL=1800
```

### Logging

The server logs the configured TTL on startup:
```
ResponseManager initialized with TTL: 3600s (1h)
```

When a request expires due to no polling activity:
```
Expired pending request: <request_id> (no poll activity for 3600s)
```

## Testing

### Test Scenario 1: Normal Operation
1. Agent sends message with `wait_for_reply=True`
2. Agent polls every 5 seconds
3. User replies after 10 minutes
4. ✅ Request completes successfully (TTL was refreshed every 5 seconds)

### Test Scenario 2: Agent Crash
1. Agent sends message with `wait_for_reply=True`
2. Agent polls for 30 seconds
3. Agent crashes (stops polling)
4. After 1 hour of no polls
5. ✅ Request expires and is cleaned up

### Test Scenario 3: Long Wait
1. Agent sends message with `wait_for_reply=True`
2. Agent polls every 5 seconds
3. User replies after 5 hours
4. ✅ Request completes successfully (TTL was refreshed continuously)

## Migration Notes

This change is **backward compatible**:
- No client changes required
- No API changes
- Existing deployments will automatically use sliding window timeout after update
- Default TTL remains 1 hour

## Performance Impact

- **Minimal**: One additional timestamp update per poll (O(1) operation)
- **Memory**: No additional memory overhead (reusing existing field)
- **CPU**: Negligible (simple timestamp comparison)

## Future Improvements

Potential enhancements:
1. Per-user TTL configuration
2. Adaptive TTL based on historical response times
3. Metrics for average wait times and timeout rates
4. Graceful degradation for high-load scenarios
