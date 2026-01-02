"""
MCP Server - FastMCP server with Telegram interaction tools.

Multi-tenant server supporting multiple Telegram bots and users.

Authentication (via MCP client headers):
    - X-Telegram-Token: Bot token from @BotFather (required)
    - X-Chat-Id: Default chat ID for operations (optional)

Tools:
    - interact: Unified tool for all user interactions (messages, questions, images, choices)
    - get_messages: Retrieve message history
    - get_bot_info: Get bot information
    - get_active_chats: List active chats

Design Notes:
    - Multi-tenant: each bot token gets its own client instance
    - Clients are lazily initialized and cached
    - Per-request context via contextvars
"""

import asyncio
import logging
import os
from typing import Literal

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from telegram_mcp.client_manager import get_current_context, get_manager, get_global_headers, ClientContext

load_dotenv()

logger = logging.getLogger(__name__)

async def _get_context_async() -> ClientContext:
    """Get current request's client context."""
    # Try contextvar first (works in non-stateless mode)
    ctx = get_current_context()
    if ctx is not None:
        return ctx
    
    # Stateless mode: get headers from task-scoped storage
    global_headers = get_global_headers()
    chat_id = global_headers.get("chat_id")
    agent_id = global_headers.get("agent_id", "default")
    
    # Get shared bot client from manager (always use the cached one)
    shared_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not shared_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN not set and no X-Telegram-Token header provided.")
    
    manager = get_manager()
    shared_context = await manager.get_or_create_client(shared_token)
    
    return ClientContext(
        token=shared_context.token,
        chat_id=chat_id,
        agent_id=agent_id,
        client=shared_context.client,
        response_manager=shared_context.response_manager,
        message_store=shared_context.message_store,
    )


def _get_context() -> ClientContext:
    """Get current request's client context or raise error."""
    ctx = get_current_context()
    if ctx is None:
        raise RuntimeError(
            "No Telegram client context. Provide X-Telegram-Token header."
        )
    return ctx


def _get_chat_id(chat_id: int | None, ctx: ClientContext | None = None) -> int:
    """Resolve chat_id from parameter or context."""
    if chat_id is not None:
        return chat_id
    if ctx is None:
        ctx = _get_context()
    if ctx.chat_id is None:
        raise RuntimeError(
            "No chat_id provided. Pass chat_id parameter or set X-Chat-Id header."
        )
    return ctx.chat_id


def _get_agent_id(agent_id: str | None, ctx: ClientContext | None = None) -> str:
    """Resolve agent_id from parameter or context."""
    if agent_id is not None:
        return agent_id
    if ctx is None:
        ctx = _get_context()
    return ctx.agent_id


def _embed_agent_in_buttons(buttons: list[list[dict]], agent_id: str) -> list[list[dict]]:
    """Embed agent_id in button callback_data for proper routing."""
    return [
        [
            {
                "text": btn.get("text", ""),
                "callback_data": f"{agent_id}:{btn.get('callback_data', '')}"
            }
            for btn in row
        ]
        for row in buttons
    ]


def _format_message(message: str, agent_id: str) -> str:
    """Format message with agent prefix using Markdown-safe characters."""
    if agent_id == "default":
        return message
    return f"• {agent_id}\n\n{message}"


mcp = FastMCP(
    name="Telegram MCP Server",
    instructions="""
    The user has Telegram MCP enabled - they're on Telegram, not the IDE.
    
    COMMUNICATE VIA TELEGRAM:
    • Post status updates as you work (like a channel)
    • Ask questions and wait for replies here
    • Confirm before destructive actions
    • Report completions and errors
    
    The user expects interaction through Telegram, not IDE chat.
    
    ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    """,
    stateless_http=True,
    transport_security={
        "enable_dns_rebinding_protection": False,
    },
)


@mcp.tool()
async def interact(
    message: str,
    wait_for_reply: bool = False,
    choices: list[str] | None = None,
    agent_id: str | None = None,
    chat_id: int | None = None,
) -> dict:
    """
    The ONE tool for all Telegram interactions. Use this to speak, ask, or get choices.
    
    Usage Examples:
    - Status Update: interact("Working on it...")
    - Ask Question: interact("What's your name?", wait_for_reply=True)
    - Yes/No: interact("Deploy?", choices=["Yes", "No"], wait_for_reply=True)
    - Pick Option: interact("Choose env:", choices=["Dev", "Prod"], wait_for_reply=True)
    
    Args:
        message: The text to send to the user.
        wait_for_reply: If True, blocks until user replies or clicks a button.
        choices: Optional list of labels for buttons (e.g. ["Yes", "No"]).
        agent_id: Identifier for the calling (sub)agent to route replies correctly.
    
    Returns:
        {
            "success": bool,
            "reply": str | None (the user's text or selected choice),
            "message_id": int
        }
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    # Prepare Buttons
    reply_markup = None
    resolved_choices = choices or []
    
    if resolved_choices:
        # Create buttons with indices as data to save space and avoid parsing issues
        # We will map them back to text on response
        button_rows = [
            [{"text": choice, "callback_data": str(i)}]
            for i, choice in enumerate(resolved_choices)
        ]
        
        embedded_buttons = _embed_agent_in_buttons(button_rows, resolved_agent_id)
        reply_markup = {"inline_keyboard": embedded_buttons}
    
    formatted_message = _format_message(message, resolved_agent_id)
    sent_message_id = None
    
    # Register pending request if waiting
    request_id = None
    if wait_for_reply:
        request_id, future = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    
    # Send Message
    try:
        # Send Text
        sent_message_id = await ctx.client.send_message(
            chat_id=resolved_chat_id,
            text=formatted_message,
            reply_markup=reply_markup,
            parse_mode=None
        )
        
        # Link message ID to pending request (for reply routing)
        if request_id:
            ctx.response_manager.set_message_id(request_id, sent_message_id)
            
    except Exception as e:
        # If sending failed, cleanup pending
        if request_id:
            ctx.response_manager.cancel(request_id, reason=str(e))
        raise e
    
    # Wait for response if needed
    reply_text = None
    if wait_for_reply and request_id:
        try:
            # wait_for_response raises error on timeout
            raw_reply = await ctx.response_manager.wait_for_response(request_id, timeout=0) # 0 = use default
            
            # Map back choice index to text if applicable
            reply_text = raw_reply
            if resolved_choices:
                try:
                    idx = int(raw_reply)
                    if 0 <= idx < len(resolved_choices):
                        reply_text = resolved_choices[idx]
                except ValueError:
                    # Not an index (user likely typed a manual reply)
                    pass
                    
        except asyncio.TimeoutError:
            return {
                "success": False,
                "error": "timed_out",
                "message_id": sent_message_id
            }
    
    return {
        "success": True,
        "reply": reply_text,
        "message_id": sent_message_id
    }


@mcp.tool()
async def get_messages(
    limit: int = 10,
    agent_id: str | None = None,
    chat_id: int | None = None,
) -> dict:
    """
    Get recent conversation history (last N messages).
    
    Args:
        limit: Number of messages to retrieve (max 50).
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    limit = min(limit, 50)
    
    messages = ctx.message_store.get_messages(chat_id=resolved_chat_id, limit=limit)
    
    return {
        "success": True,
        "messages": [msg.to_dict() for msg in messages],
        "count": len(messages),
    }


@mcp.tool()
async def get_bot_info() -> dict:
    """Get connected bot information."""
    ctx = await _get_context_async()
    info = await ctx.client.get_bot_info()
    return {
        "success": True,
        "bot": info
    }


@mcp.tool()
async def get_active_chats() -> dict:
    """List chats that have interacted with this bot."""
    ctx = await _get_context_async()
    chat_ids = ctx.message_store.get_chat_ids()
    return {
        "success": True,
        "chat_ids": chat_ids,
        "count": len(chat_ids)
    }


def create_server() -> FastMCP:
    """Factory function to create the MCP server instance."""
    return mcp
