# Product Overview

Telegram MCP Server - A Model Context Protocol (MCP) server that bridges AI agents with Telegram users.

## Purpose

Enables AI agents to communicate with users via Telegram instead of IDE chat. Agents can send updates, ask questions, and wait for user responses through Telegram's interface.

## Key Capabilities

- **Blocking tools**: `ask_user`, `ask_yes_no`, `ask_choice`, `confirm_action` - wait for user response
- **Non-blocking tools**: `send_update`, `send_photo` - fire-and-forget notifications
- **Multi-agent support**: Multiple agents share one bot, isolated via `agent_id`
- **Smart reply routing**: Button clicks and reply-to-message automatically route to correct agent

## Deployment Modes

1. **Shared Bot Mode** (recommended): Server holds bot token, users provide only `X-Chat-Id` header
2. **Multi-Tenant Mode**: Users provide their own `X-Telegram-Token` + `X-Chat-Id` headers

## Target Users

AI agent developers who want their agents to interact with users through Telegram rather than IDE interfaces.
