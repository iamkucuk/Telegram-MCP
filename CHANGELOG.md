# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- **Sliding Window Timeout**: Implemented sliding window timeout mechanism for pending requests
  - Timeout now resets on each poll request from the MCP client
  - Requests expire only after 1 hour of no polling activity (configurable via `REQUEST_TTL`)
  - Allows indefinite waiting as long as the agent remains active
  - Automatically detects and cleans up abandoned agents
  - All expiry checks now use `last_poll` timestamp instead of `created_at`

### Added
- `refreshPending()` method in ResponseManager to update TTL on each poll
- `last_poll` field to PendingRequest type for tracking last polling activity
- Environment variable `REQUEST_TTL` to configure sliding window timeout (default: 3600 seconds)
- Logging of TTL configuration on ResponseManager initialization

### Technical Details
- Modified `response-manager.ts`:
  - Added `last_poll` field initialization in `createPending()`
  - Created `refreshPending()` method to update `last_poll` timestamp
  - Updated all expiry checks to use `last_poll` instead of `created_at`:
    - `isExpired()`
    - `getPending()`
    - `resolveByMessageId()`
    - `resolve()`
    - `cleanupExpired()`
    - `_cleanupStaleForKey()`
- Modified `app.ts`:
  - Added `refreshPending()` call in `/api/poll` endpoint before `waitForResponse()`
- Updated documentation in steering files to reflect sliding window behavior

### Benefits
- Prevents premature timeout of long-running agent sessions
- Automatically cleans up truly abandoned requests
- More robust handling of agent lifecycle
- Better resource management for multi-tenant deployments

## [1.0.0] - 2024-01-XX

### Added
- Initial TypeScript rewrite of Telegram MCP Server
- Express-based HTTP API
- Multi-tenant client management
- Message history tracking
- Analytics and metrics
- Markdown table rendering with image support
- Docker deployment configuration
