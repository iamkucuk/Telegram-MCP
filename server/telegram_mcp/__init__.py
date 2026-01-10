"""
Telegram MCP Server

A Model Context Protocol (MCP) server that enables AI agents to interact with Telegram.
Supports both blocking (wait for user reply) and non-blocking (fire-and-forget) operations.

Main Components:
    - TelegramMCPServer: The FastMCP server with tools
    - TelegramClient: Wrapper for Telegram Bot API
    - ResponseManager: Handles blocking call correlation
    - MessageStore: Manages message history

Usage:
    python -m telegram_mcp
    
Environment Variables:
    TELEGRAM_BOT_TOKEN: Your Telegram bot token from @BotFather
"""

from telegram_mcp.server import create_server, mcp

__version__ = "0.1.0"
__all__ = ["create_server", "mcp", "__version__"]
