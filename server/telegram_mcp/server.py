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

from telegram_mcp.client_manager import (
    get_current_context, get_manager, get_global_headers, 
    get_stdio_context, ClientContext
)
from telegram_mcp import metrics

# Telegram Markdown converter
try:
    import telegramify_markdown
    HAS_TELEGRAMIFY = True
except ImportError:
    HAS_TELEGRAMIFY = False

load_dotenv()

logger = logging.getLogger(__name__)

async def _get_context_async() -> ClientContext:
    """Get current request's client context."""
    # 1. Try stdio context first (simple module-level storage for stdio mode)
    ctx = get_stdio_context()
    if ctx is not None:
        return ctx
    
    # 2. Try contextvar (works in HTTP mode with middleware)
    ctx = get_current_context()
    if ctx is not None:
        return ctx
    
    # 3. Stateless HTTP mode: get headers from task-scoped storage
    global_headers = get_global_headers()
    chat_id = global_headers.get("chat_id")
    agent_id = global_headers.get("agent_id", "default")
    project_name = global_headers.get("agent_name")
    session_name = global_headers.get("session_name")
    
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
        project_name=project_name,
        session_name=session_name,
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


def _format_message(
    message: str,
    agent_id: str,
    wait_for_reply: bool = False,
    project_name: str | None = None,
    session_name: str | None = None,
) -> tuple[str, str | None]:
    """Format message with header (project/session) and reply indicator.
    
    Converts standard Markdown to Telegram's MarkdownV2 format using
    telegramify-markdown library for proper rendering.
    
    Args:
        message: The message text to format (can contain Markdown).
        agent_id: Agent identifier for multi-agent routing (technical ID).
        wait_for_reply: If True, adds visual indicator that AI is waiting for response.
        project_name: Project/repository name for display.
        session_name: Task/session context for display.
        
    Returns:
        Tuple of (formatted_message, parse_mode)
    """
    # Build the message parts
    parts = []
    
    # Build header with project name and/or session name
    header_parts = []
    
    # Use project_name if provided, otherwise fall back to agent_id (if not "default")
    display_name = project_name or (agent_id if agent_id != "default" else None)
    if display_name:
        header_parts.append(f"🤖 {display_name}")
    
    if session_name:
        header_parts.append(f"📋 {session_name}")
    
    # Add header if there's anything to show
    if header_parts:
        parts.append(" • ".join(header_parts))
        parts.append("─" * 20)  # Visual separator
    
    parts.append(message)
    
    # Add waiting indicator
    if wait_for_reply:
        parts.append("")  # Empty line
        parts.append("⏳ Waiting for your reply...")
    
    full_message = "\n".join(parts)
    
    # Convert to Telegram MarkdownV2 if library is available
    if HAS_TELEGRAMIFY:
        try:
            formatted = telegramify_markdown.markdownify(
                full_message,
                max_line_length=None,
                normalize_whitespace=False,
            )
            return formatted, "MarkdownV2"
        except Exception as e:
            logger.warning(f"Failed to convert markdown: {e}, using plain text")
            return full_message, None
    
    return full_message, None


def _map_choice_index(raw_reply: str, choices: list[str] | None) -> str:
    """Map a choice index back to the original choice text."""
    if not choices:
        return raw_reply
    try:
        idx = int(raw_reply)
        if 0 <= idx < len(choices):
            return choices[idx]
    except ValueError:
        # Not an index (user likely typed a manual reply)
        pass
    return raw_reply


async def send_message(
    ctx: "ClientContext",
    message: str,
    choices: list[str] | None = None,
    wait_for_reply: bool = False,
) -> tuple[int | None, str | None, list[str]]:
    """
    Core function to send a Telegram message.
    
    Returns: (message_id, request_id, resolved_choices)
    """
    from telegram_mcp.client_manager import ClientContext
    
    chat_id = ctx.chat_id
    agent_id = ctx.agent_id
    
    if not chat_id:
        raise ValueError("chat_id is required")
    
    # Prepare buttons
    reply_markup = None
    resolved_choices = choices or []
    
    if resolved_choices:
        button_rows = [
            [{"text": choice, "callback_data": str(i)}]
            for i, choice in enumerate(resolved_choices)
        ]
        embedded_buttons = _embed_agent_in_buttons(button_rows, agent_id)
        reply_markup = {"inline_keyboard": embedded_buttons}
    
    formatted_message, parse_mode = _format_message(
        message, agent_id, wait_for_reply,
        project_name=ctx.project_name, session_name=ctx.session_name
    )
    
    # Register pending request if waiting
    request_id = None
    if wait_for_reply:
        project = ctx.project_name or agent_id
        session = ctx.session_name or "default"
        request_id, _ = await ctx.response_manager.create_pending(
            chat_id, agent_id,
            project_name=project, session_name=session
        )
    
    # Send message
    sent_message_id = None
    try:
        sent_message_id = await ctx.client.send_message(
            chat_id=chat_id,
            text=formatted_message,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        
        if request_id:
            ctx.response_manager.set_message_id(request_id, sent_message_id)
            # Register waiting session for /waiting command
            project = ctx.project_name or agent_id
            session = ctx.session_name or "default"
            ctx.response_manager.register_waiting_session(
                chat_id=chat_id,
                project_name=project,
                session_name=session,
                request_id=request_id,
                message_id=sent_message_id,
            )
        
        # Track metrics
        metrics.track_message_sent("text")
        if wait_for_reply:
            pass  # Will be tracked when completed/cancelled
        if resolved_choices:
            metrics.track_button_choices()
            
    except Exception as e:
        if request_id:
            ctx.response_manager.cancel(request_id, reason=str(e))
        raise
    
    return sent_message_id, request_id, resolved_choices


mcp = FastMCP(
    name="Telegram MCP Server",
    instructions="""
Telegram is your ONLY communication channel with the user. Follow these rules:

1. USE TELEGRAM FOR EVERYTHING
   - All status updates, questions, results go through interact()
   - Never assume the user can see your internal actions

2. ALWAYS END WITH wait_for_reply=True
   - After completing any task: interact("Done! What's next?", wait_for_reply=True)
   - This keeps the conversation alive and lets user give next instructions
   - NEVER just end without asking - the user expects continued interaction

3. ACKNOWLEDGE IMMEDIATELY
   - After receiving a reply, send acknowledgement before doing work
   - Example: "Got it! Working on that now..."

Examples:
    result = interact("What should I do?", wait_for_reply=True)
    interact(f"Got it! Working on: {result['reply']}")  # <-- Acknowledge!
    # ... then do the work

The user is NOT watching the IDE - they expect all communication via Telegram.
""",
    stateless_http=False,
    transport_security={
        "enable_dns_rebinding_protection": False,
    },
)


@mcp.tool()
async def interact(
    message: str | None = None,
    wait_for_reply: bool = False,
    choices: list[str] | None = None,
    media_type: str | None = None,
    media_url: str | None = None,
) -> dict:
    """
    Send a message or media to the user via Telegram.
    
    WHEN TO USE:
    First, ask the user (in your chat) if they'll be away or prefer Telegram.
    If yes, use Telegram for ALL communication during that session.
    
    KEEPING THE LOOP ALIVE:
    In Telegram mode, DON'T just end after completing a task.
    Instead: interact("Done! What's next?", wait_for_reply=True)
    Then treat their reply as your next task and keep going.
    
    CRITICAL - ALWAYS ACKNOWLEDGE USER REPLIES:
    After receiving a user's reply, IMMEDIATELY send an acknowledgement so they 
    know you received their input. Users can't see your IDE - without acknowledgement,
    they don't know if you're working on their request or if something broke.
    
    Examples:
    - result = interact("What should I do?", wait_for_reply=True)
      interact(f"Got it! Working on: {result['reply']}")  # <-- Acknowledge first!
      # ... then do the actual work
      
    - result = interact("Delete?", choices=["Yes", "No"], wait_for_reply=True)
      if result["reply"] == "Yes":
          interact("Deleting now...")  # <-- Acknowledge before action!
          # ... perform deletion
          
    - interact("Working on it...")  # Status update
    - interact("Done! What's next?", wait_for_reply=True)  # Ask for next task
    
    - interact("Here's the image:", media_type="photo", media_url="https://...")  # Send media
    
    Args:
        message: Text to send (optional if sending media).
        wait_for_reply: Block until user replies.
        choices: Button labels for quick replies.
        media_type: Type of media - "photo", "video", "audio", or "document".
        media_url: URL of the media file to send.
    
    Returns:
        For text replies: {"reply": "user's text"}
        For media replies: {"reply": {"text": "caption", "media": {"type": "photo", "url": "..."}}}
        When not waiting: {"reply": None, "message_id": 123}
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(None, ctx)
    resolved_agent_id = _get_agent_id(None, ctx)
    
    if not message and not media_url:
        raise ValueError("Either message or media_url must be provided")
    
    sent_message_id = None
    request_id = None
    resolved_choices = choices or []
    
    # Send media if provided
    if media_url:
        if media_type == "photo":
            sent_message_id = await ctx.client.send_photo(resolved_chat_id, media_url, message)
        elif media_type == "video":
            sent_message_id = await ctx.client.send_video(resolved_chat_id, media_url, message)
        elif media_type == "audio":
            sent_message_id = await ctx.client.send_audio(resolved_chat_id, media_url, message)
        elif media_type == "document":
            sent_message_id = await ctx.client.send_document(resolved_chat_id, media_url, message)
        else:
            sent_message_id = await ctx.client.send_document(resolved_chat_id, media_url, message)
        
        # If waiting for reply with media, create pending request
        if wait_for_reply:
            request_id, _ = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
    else:
        # Text-only message
        reply_markup = None
        
        if resolved_choices:
            button_rows = [
                [{"text": choice, "callback_data": str(i)}]
                for i, choice in enumerate(resolved_choices)
            ]
            embedded_buttons = _embed_agent_in_buttons(button_rows, resolved_agent_id)
            reply_markup = {"inline_keyboard": embedded_buttons}
        
        formatted_message = _format_message(
            message, resolved_agent_id, wait_for_reply,
            project_name=ctx.project_name, session_name=ctx.session_name
        )
        
        if wait_for_reply:
            request_id, _ = await ctx.response_manager.create_pending(resolved_chat_id, resolved_agent_id)
        
        try:
            sent_message_id = await ctx.client.send_message(
                chat_id=resolved_chat_id,
                text=formatted_message,
                reply_markup=reply_markup,
                parse_mode=None
            )
            
            if request_id:
                ctx.response_manager.set_message_id(request_id, sent_message_id)
                
        except Exception as e:
            if request_id:
                ctx.response_manager.cancel(request_id, reason=str(e))
            raise e
    
    # Wait for response if requested
    reply_text = None
    if wait_for_reply and request_id:
        raw_reply = await ctx.response_manager.wait_for_response(request_id, timeout=0)
        reply_text = _map_choice_index(raw_reply, resolved_choices)
    
    return {
        "success": True,
        "status": "completed" if wait_for_reply else "sent",
        "reply": reply_text,
        "message_id": sent_message_id
    }


@mcp.tool()
async def get_messages(
    limit: int = 10,
) -> dict:
    """
    Get recent Telegram conversation history. Useful to understand what was discussed.
    
    Args:
        limit: Number of messages (1-50, default 10).
    
    Returns:
        messages: List of message objects with text, sender, timestamp.
        count: Number of messages.
    """
    ctx = await _get_context_async()
    resolved_chat_id = _get_chat_id(None, ctx)
    limit = min(limit, 50)
    
    messages = ctx.message_store.get_messages(chat_id=resolved_chat_id, limit=limit)
    
    return {
        "success": True,
        "messages": [msg.to_dict() for msg in messages],
        "count": len(messages),
    }


def create_server() -> FastMCP:
    """Factory function to create the MCP server instance."""
    return mcp

