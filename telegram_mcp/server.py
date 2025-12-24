"""
MCP Server - FastMCP server with Telegram interaction tools.

Multi-tenant server supporting multiple Telegram bots and users.

Authentication (via MCP client headers):
    - X-Telegram-Token: Bot token from @BotFather (required)
    - X-Chat-Id: Default chat ID for operations (optional)

Tools:
    - send_update: Non-blocking message send
    - ask_user: Blocking message send (waits for reply)
    - ask_yes_no: Yes/No question with buttons
    - ask_choice: Multiple choice with buttons
    - confirm_action: Confirmation dialog
    - send_photo: Send photo via URL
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
from contextlib import asynccontextmanager
from typing import AsyncIterator

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from telegram_mcp.client_manager import get_current_context, get_manager, get_global_headers, ClientContext

load_dotenv()

logger = logging.getLogger(__name__)

# Cache for shared bot context
_shared_context: ClientContext | None = None


async def _get_context_async() -> ClientContext:
    """Get current request's client context."""
    global _shared_context
    
    # Try contextvar first (works in non-stateless mode)
    ctx = get_current_context()
    if ctx is not None:
        return ctx
    
    # Stateless mode: get headers from task-scoped storage
    global_headers = get_global_headers()
    chat_id = global_headers.get("chat_id")
    agent_id = global_headers.get("agent_id", "default")
    
    # Get shared bot client
    shared_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not shared_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN not set and no X-Telegram-Token header provided.")
    
    if _shared_context is None:
        manager = get_manager()
        _shared_context = await manager.get_or_create_client(shared_token)
    
    return ClientContext(
        token=_shared_context.token,
        chat_id=chat_id,
        agent_id=agent_id,
        client=_shared_context.client,
        response_manager=_shared_context.response_manager,
        message_store=_shared_context.message_store,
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
async def send_update(
    message: str,
    agent_id: str | None = None,
    chat_id: int | None = None,
    parse_mode: str = "None",
    buttons: list[list[dict]] | None = None,
) -> dict:
    """
    Tell the user something. Use this to keep them informed.
    
    ONE-WAY: Does NOT wait for response. Use ask_user if you need a reply.
    
    Examples: "Starting task...", "Found 3 files", "✅ Done!"
    
    Args:
        message: What to tell the user. Supports **bold** and _italic_.
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, message_id, chat_id}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    formatted_message = _format_message(message, resolved_agent_id)
    
    reply_markup = None
    if buttons:
        reply_markup = {"inline_keyboard": buttons}
    
    message_id = await ctx.client.send_message(
        chat_id=resolved_chat_id,
        text=formatted_message,
        parse_mode=parse_mode if parse_mode != "None" else None,
        reply_markup=reply_markup,
    )
    
    return {
        "success": True,
        "message_id": message_id,
        "chat_id": resolved_chat_id,
    }


@mcp.tool()
async def ask_user(
    message: str, 
    agent_id: str | None = None,
    chat_id: int | None = None,
    timeout_seconds: float = 0,
    parse_mode: str = "None",
    buttons: list[list[dict]] | None = None,
) -> dict:
    """
    Ask the user something and WAIT for their reply.
    
    Use when you need free-form input: names, descriptions, preferences.
    The tool blocks until the user responds.
    
    Args:
        message: Your question. Be clear about what you need.
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
        timeout_seconds: 0 = wait forever (default). Set >0 to timeout.
    
    Returns: {success, reply, timed_out}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    request_id, future = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    
    reply_markup = None
    if buttons:
        # Embed agent_id in callback_data for proper routing
        embedded_buttons = _embed_agent_in_buttons(buttons, resolved_agent_id)
        reply_markup = {"inline_keyboard": embedded_buttons}
    
    formatted_message = _format_message(message, resolved_agent_id)
    
    message_id = await ctx.client.send_message(
        chat_id=resolved_chat_id,
        text=formatted_message,
        parse_mode=parse_mode if parse_mode != "None" else None,
        reply_markup=reply_markup,
    )
    
    ctx.response_manager.set_message_id(request_id, message_id)
    
    try:
        reply = await ctx.response_manager.wait_for_response(
            request_id=request_id,
            timeout=timeout_seconds,
        )
        
        return {
            "success": True,
            "reply": reply,
            "timed_out": False,
            "question_message_id": message_id,
        }
    except asyncio.TimeoutError:
        return {
            "success": False,
            "reply": None,
            "timed_out": True,
            "question_message_id": message_id,
        }


@mcp.tool()
async def ask_yes_no(
    question: str,
    agent_id: str | None = None,
    chat_id: int | None = None,
) -> dict:
    """
    Ask YES or NO. Shows two buttons, waits for click.
    
    Use for: "Should I continue?", "Is this correct?", "Delete this?"
    
    Args:
        question: What you're asking yes/no about.
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, answer: "yes"|"no", is_yes: bool}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    request_id, future = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    
    buttons = [[
        {"text": "✅ Yes", "callback_data": "yes"},
        {"text": "❌ No", "callback_data": "no"},
    ]]
    embedded_buttons = _embed_agent_in_buttons(buttons, resolved_agent_id)
    
    formatted_question = _format_message(question, resolved_agent_id)
    
    message_id = await ctx.client.send_message(
        chat_id=resolved_chat_id,
        text=formatted_question,
        parse_mode=None,
        reply_markup={"inline_keyboard": embedded_buttons},
    )
    
    ctx.response_manager.set_message_id(request_id, message_id)
    reply = await ctx.response_manager.wait_for_response(request_id, timeout=0)
    
    return {
        "success": True,
        "answer": reply,
        "is_yes": reply == "yes",
    }


@mcp.tool()
async def ask_choice(
    question: str,
    choices: list[str],
    agent_id: str | None = None,
    chat_id: int | None = None,
) -> dict:
    """
    Ask user to pick ONE option. Shows buttons, waits for click.
    
    Use for: selecting files, choosing actions, picking settings.
    
    Args:
        question: What they're choosing.
        choices: List of options, e.g., ["Option A", "Option B", "Option C"]
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, choice: str, index: int}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    request_id, future = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    buttons = [[{"text": choice, "callback_data": str(i)}] for i, choice in enumerate(choices)]
    embedded_buttons = _embed_agent_in_buttons(buttons, resolved_agent_id)
    
    formatted_question = _format_message(question, resolved_agent_id)
    
    message_id = await ctx.client.send_message(
        chat_id=resolved_chat_id,
        text=formatted_question,
        parse_mode=None,
        reply_markup={"inline_keyboard": embedded_buttons},
    )
    
    ctx.response_manager.set_message_id(request_id, message_id)
    reply = await ctx.response_manager.wait_for_response(request_id, timeout=0)
    
    index = int(reply)
    return {
        "success": True,
        "choice": choices[index],
        "index": index,
    }


@mcp.tool()
async def confirm_action(
    action_description: str,
    agent_id: str | None = None,
    chat_id: int | None = None,
) -> dict:
    """
    Ask user to CONFIRM before a risky/important action.
    
    Use before: deleting, overwriting, deploying, sending emails, etc.
    Shows ✅ Confirm and ❌ Cancel buttons.
    
    Args:
        action_description: What will happen if they confirm.
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, confirmed: bool}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    request_id, future = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    
    buttons = [[
        {"text": "✅ Confirm", "callback_data": "confirm"},
        {"text": "❌ Cancel", "callback_data": "cancel"},
    ]]
    embedded_buttons = _embed_agent_in_buttons(buttons, resolved_agent_id)
    
    confirmation_text = f"⚠️ Confirmation Required\n\n{action_description}"
    formatted_message = _format_message(confirmation_text, resolved_agent_id)
    
    message_id = await ctx.client.send_message(
        chat_id=resolved_chat_id,
        text=formatted_message,
        parse_mode=None,
        reply_markup={"inline_keyboard": embedded_buttons},
    )
    
    ctx.response_manager.set_message_id(request_id, message_id)
    reply = await ctx.response_manager.wait_for_response(request_id, timeout=0)
    
    return {
        "success": True,
        "confirmed": reply == "confirm",
    }


@mcp.tool()
async def get_messages(
    agent_id: str | None = None,
    limit: int = 10,
    chat_id: int | None = None,
) -> dict:
    """
    Get recent conversation history.
    
    HISTORY ONLY: Returns past messages, does NOT wait for new ones.
    To get user input, use ask_user instead - it blocks until reply.
    
    Args:
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
        limit: How many messages (default 10, max 100).
    
    Returns: {success, messages: list, count: int}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    limit = min(limit, 100)
    
    messages = ctx.message_store.get_messages(chat_id=resolved_chat_id, limit=limit)
    
    return {
        "success": True,
        "messages": [msg.to_dict() for msg in messages],
        "count": len(messages),
    }


@mcp.tool()
async def get_bot_info(agent_id: str | None = None) -> dict:
    """
    Get bot info. Use to verify connection is working.
    
    Args:
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, bot_id, bot_username, bot_name}
    """
    ctx = await _get_context_async()
    info = await ctx.client.get_bot_info()
    
    return {
        "success": True,
        "bot_id": info["id"],
        "bot_username": info["username"],
        "bot_name": info["first_name"],
    }


@mcp.tool()
async def get_active_chats(agent_id: str | None = None) -> dict:
    """
    List all chats that have messaged the bot.
    
    Use if you need to find the user's chat_id.
    
    Args:
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
    
    Returns: {success, chat_ids: list, count: int}
    """
    ctx = await _get_context_async()
    chat_ids = ctx.message_store.get_chat_ids()
    
    return {
        "success": True,
        "chat_ids": chat_ids,
        "count": len(chat_ids),
    }


@mcp.tool()
async def send_photo(
    photo_url: str,
    agent_id: str | None = None,
    caption: str = "",
    chat_id: int | None = None,
    parse_mode: str = "None",
) -> dict:
    """
    Send a photo to the user.
    
    Use for: screenshots, diagrams, generated images, charts.
    
    Args:
        photo_url: Public URL of the image.
        agent_id: Identifier as 'project_name:session_intent' (e.g., 'myapp:add-auth', 'webapp:fix-login-bug'). Infer project from git/folder, session from current task.
        caption: Optional text below the photo.
    
    Returns: {success, message_id, chat_id}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(chat_id, ctx)
    resolved_agent_id = _get_agent_id(agent_id, ctx)
    
    formatted_caption = _format_message(caption, resolved_agent_id) if caption else ""
    
    message = await ctx.client.bot.send_photo(
        chat_id=resolved_chat_id,
        photo=photo_url,
        caption=formatted_caption,
        parse_mode=parse_mode if parse_mode != "None" else None,
    )
    
    ctx.message_store.add_outgoing(
        chat_id=resolved_chat_id,
        message_id=message.message_id,
        text=f"[Photo: {caption or 'no caption'}]",
    )
    
    return {
        "success": True,
        "message_id": message.message_id,
        "chat_id": resolved_chat_id,
    }


def create_server() -> FastMCP:
    """
    Factory function to create the MCP server instance.
    
    Returns:
        Configured FastMCP server instance
    """
    return mcp
