"""
Entry point for the Telegram MCP Server.

Run with:
    python -m telegram_mcp
    
Or with custom options:
    python -m telegram_mcp --port 8080 --host 0.0.0.0

Authentication (via MCP client config):
    "telegram-mcp": {
      "headers": {
        "X-Telegram-Token": "your-bot-token",
        "X-Chat-Id": "your-chat-id"
      },
      "serverUrl": "http://localhost:8000/mcp"
    }

Or via environment variables:
    TELEGRAM_BOT_TOKEN: Your bot token from @BotFather
    TELEGRAM_CHAT_ID: Default chat ID
"""

import argparse
import contextlib
import logging
import os
import sys

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Mount, Route
from starlette.responses import JSONResponse, HTMLResponse
from pathlib import Path

from telegram_mcp.server import mcp
from telegram_mcp.client_manager import (
    get_manager, init_manager, shutdown_manager,
    set_current_context, clear_current_context,
    set_global_headers, clear_global_headers,
    set_stdio_context, clear_stdio_context, ClientContext,
)
from telegram_mcp.analytics import get_analytics


class AuthMiddleware(BaseHTTPMiddleware):
    """Middleware to extract auth headers and initialize per-request client."""
    
    async def dispatch(self, request, call_next):
        # Token from header OR fallback to server's shared bot token
        token = request.headers.get("X-Telegram-Token") or os.environ.get("TELEGRAM_BOT_TOKEN")
        chat_id = request.headers.get("X-Chat-Id")
        agent_id = request.headers.get("X-Agent-Id", "default")
        
        if token:
            try:
                manager = get_manager()
                context = await manager.get_or_create_client(token)
                chat_id_int = int(chat_id) if chat_id else None
                set_current_context(context, chat_id_int, agent_id)
                # Also set global headers for stateless mode (anyio task boundary workaround)
                set_global_headers(chat_id_int, agent_id)
                # Track analytics
                if chat_id_int and request.url.path.startswith("/mcp"):
                    get_analytics().track_request(chat_id_int)
            except Exception as e:
                logging.getLogger(__name__).error(f"Auth middleware error: {e}")
        
        try:
            return await call_next(request)
        finally:
            clear_current_context()
            clear_global_headers()


async def health_check(request):
    """Health check endpoint for monitoring."""
    return JSONResponse({
        "status": "healthy",
        "service": "telegram-mcp-server",
    })


async def stats_endpoint(request):
    """Analytics stats endpoint."""
    return JSONResponse(get_analytics().get_stats())


# ============================================================================
# REST API Endpoints (for thin stdio client)
# ============================================================================

async def api_interact(request):
    """
    REST API endpoint for sending messages via Telegram.
    
    POST /api/interact
    Headers: X-Chat-Id (required)
    Body: {"message": "...", "wait_for_reply": false, "choices": [...]}
    
    Returns:
        - If wait_for_reply=False: {"reply": null, "message_id": 123}
        - If wait_for_reply=True: {"request_id": "xxx", "message_id": 123}
          Then poll /api/poll?request_id=xxx until reply is received.
    """
    import os
    from starlette.responses import Response
    from telegram_mcp.client_manager import ClientContext
    
    # Get chat_id from header (required for isolation)
    chat_id_str = request.headers.get("X-Chat-Id")
    if not chat_id_str:
        return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
    
    try:
        chat_id = int(chat_id_str)
    except ValueError:
        return JSONResponse({"error": "Invalid X-Chat-Id"}, status_code=400)
    
    agent_id = request.headers.get("X-Agent-Id", "default")
    
    # Get shared bot token from environment
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return JSONResponse({"error": "Server not configured"}, status_code=500)
    
    # Parse body
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    
    message = body.get("message")
    if not message:
        return JSONResponse({"error": "message field required"}, status_code=400)
    
    wait_for_reply = body.get("wait_for_reply", False)
    choices = body.get("choices")
    
    # Get or create client
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    # Create context with user's chat_id
    ctx = ClientContext(
        token=token,
        chat_id=chat_id,
        agent_id=agent_id,
        client=base_context.client,
        response_manager=base_context.response_manager,
        message_store=base_context.message_store,
    )
    
    # Send message
    from telegram_mcp.server import send_message
    
    sent_message_id, request_id, resolved_choices = await send_message(
        ctx, message, choices, wait_for_reply
    )
    
    # If waiting, return request_id for polling (don't block)
    if wait_for_reply and request_id:
        # Store choices for poll endpoint to use later
        ctx.response_manager.store_choices(request_id, resolved_choices)
        return JSONResponse({
            "status": "pending",
            "request_id": request_id,
            "message_id": sent_message_id,
        })
    
    return JSONResponse({"reply": None, "message_id": sent_message_id})


async def api_send_media(request):
    """
    REST API endpoint for sending media (photos, videos, audio, documents).
    
    POST /api/media
    Headers: X-Chat-Id (required)
    Body: {
        "type": "photo" | "video" | "audio" | "document",
        "url": "https://..." or file_id,
        "caption": "optional caption"
    }
    """
    import os
    from telegram_mcp.client_manager import ClientContext
    
    # Get chat_id from header
    chat_id_str = request.headers.get("X-Chat-Id")
    if not chat_id_str:
        return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
    
    try:
        chat_id = int(chat_id_str)
    except ValueError:
        return JSONResponse({"error": "Invalid X-Chat-Id"}, status_code=400)
    
    # Get shared bot token
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return JSONResponse({"error": "Server not configured"}, status_code=500)
    
    # Parse body
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    
    media_type = body.get("type")
    media_url = body.get("url")
    caption = body.get("caption")
    
    if not media_type:
        return JSONResponse({"error": "type field required (photo, video, audio, document)"}, status_code=400)
    if not media_url:
        return JSONResponse({"error": "url field required"}, status_code=400)
    if media_type not in ["photo", "video", "audio", "document"]:
        return JSONResponse({"error": "type must be one of: photo, video, audio, document"}, status_code=400)
    
    # Get client
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    # Send media based on type
    try:
        if media_type == "photo":
            message_id = await base_context.client.send_photo(chat_id, media_url, caption)
        elif media_type == "video":
            message_id = await base_context.client.send_video(chat_id, media_url, caption)
        elif media_type == "audio":
            message_id = await base_context.client.send_audio(chat_id, media_url, caption)
        else:  # document
            message_id = await base_context.client.send_document(chat_id, media_url, caption)
        
        return JSONResponse({"message_id": message_id})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def api_get_file(request):
    """
    REST API endpoint for getting file download URL from file_id.
    
    GET /api/file?file_id=xxx
    Headers: X-Chat-Id (required for authentication)
    """
    import os
    
    # Validate chat_id (for auth)
    chat_id_str = request.headers.get("X-Chat-Id")
    if not chat_id_str:
        return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
    
    file_id = request.query_params.get("file_id")
    if not file_id:
        return JSONResponse({"error": "file_id required"}, status_code=400)
    
    # Get shared bot token
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return JSONResponse({"error": "Server not configured"}, status_code=500)
    
    # Get client
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    try:
        file_url = await base_context.client.get_file_url(file_id)
        return JSONResponse({"url": file_url})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def api_poll(request):
    """
    Poll for reply status.
    
    GET /api/poll?request_id=xxx
    Headers: X-Chat-Id (required, for isolation)
    
    Returns:
        - {"status": "pending"} if still waiting
        - {"status": "completed", "reply": "..."} when user replies
    """
    import os
    from telegram_mcp.client_manager import ClientContext
    from telegram_mcp.server import _map_choice_index
    
    # Validate chat_id
    chat_id_str = request.headers.get("X-Chat-Id")
    if not chat_id_str:
        return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
    
    try:
        chat_id = int(chat_id_str)
    except ValueError:
        return JSONResponse({"error": "Invalid X-Chat-Id"}, status_code=400)
    
    request_id = request.query_params.get("request_id")
    if not request_id:
        return JSONResponse({"error": "request_id required"}, status_code=400)
    
    # Get client
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return JSONResponse({"error": "Server not configured"}, status_code=500)
    
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    # Validate request belongs to this chat_id (isolation check)
    pending = base_context.response_manager.get_pending(request_id)
    if not pending:
        return JSONResponse({"error": "Request not found or expired"}, status_code=404)
    
    if pending.chat_id != chat_id:
        return JSONResponse({"error": "Request not found"}, status_code=404)
    
    # Check if the future is already resolved
    if pending.future.done():
        try:
            raw_reply = pending.future.result()
            choices = base_context.response_manager.get_choices(request_id)
            reply = _map_choice_index(raw_reply, choices)
            base_context.response_manager._cleanup(request_id)
            return JSONResponse({"status": "completed", "reply": reply})
        except Exception as e:
            return JSONResponse({"error": str(e)}, status_code=500)
    
    # Wait a bit for a response (30s max, proxy-friendly)
    import asyncio
    try:
        raw_reply = await asyncio.wait_for(asyncio.shield(pending.future), timeout=30.0)
        choices = base_context.response_manager.get_choices(request_id)
        reply = _map_choice_index(raw_reply, choices)
        base_context.response_manager._cleanup(request_id)
        return JSONResponse({"status": "completed", "reply": reply})
    except asyncio.TimeoutError:
        # Still pending, client should poll again
        return JSONResponse({"status": "pending"})
    except asyncio.CancelledError:
        return JSONResponse({"status": "pending"})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def api_messages(request):
    """
    REST API endpoint for getting message history.
    
    GET /api/messages
    Headers: X-Chat-Id (required)
    Query: limit (optional, default 10)
    """
    import os
    from telegram_mcp.client_manager import ClientContext
    
    # Get chat_id from header
    chat_id_str = request.headers.get("X-Chat-Id")
    if not chat_id_str:
        return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
    
    try:
        chat_id = int(chat_id_str)
    except ValueError:
        return JSONResponse({"error": "Invalid X-Chat-Id"}, status_code=400)
    
    # Get shared bot token
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return JSONResponse({"error": "Server not configured"}, status_code=500)
    
    # Parse limit
    limit = int(request.query_params.get("limit", 10))
    limit = max(1, min(50, limit))
    
    # Get or create client
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    # Get messages for this chat (isolated)
    messages = base_context.message_store.get_messages(chat_id, limit=limit)
    
    return JSONResponse({
        "messages": [
            {"text": m.text, "from": m.from_user, "timestamp": m.timestamp.isoformat()}
            for m in messages
        ],
        "count": len(messages),
    })


def main() -> None:
    """
    Main entry point for the Telegram MCP Server.
    
    Parses command line arguments and starts the server
    with the appropriate transport configuration.
    """
    parser = argparse.ArgumentParser(
        description="Telegram MCP Server - Enable AI agents to interact with Telegram",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m telegram_mcp                    # Run with defaults (stdio transport)
  python -m telegram_mcp --http             # Run with streamable HTTP on port 8000
  python -m telegram_mcp --http --port 8080 # Run HTTP on custom port

Environment Variables:
  TELEGRAM_BOT_TOKEN    Your Telegram bot token from @BotFather (required)
        """,
    )
    
    parser.add_argument(
        "--http",
        action="store_true",
        help="Use streamable HTTP transport instead of stdio",
    )
    
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for HTTP transport (default: 8000)",
    )
    
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host for HTTP transport (default: 127.0.0.1)",
    )
    
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )
    
    args = parser.parse_args()
    
    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        stream=sys.stderr,
    )
    
    if args.http:
        @contextlib.asynccontextmanager
        async def combined_lifespan(app: Starlette):
            """Combined lifespan: start client manager + MCP session manager."""
            await init_manager()
            async with mcp.session_manager.run():
                yield
            await shutdown_manager()
        
        async def landing_page(request):
            """Serve the landing page."""
            landing_path = Path(__file__).parent.parent / "landing" / "index.html"
            if landing_path.exists():
                return HTMLResponse(landing_path.read_text())
            return HTMLResponse("<h1>Telegram MCP Server</h1><p>Landing page not found.</p>")
        
        mcp_app = mcp.streamable_http_app()
        
        starlette_app = Starlette(
            routes=[
                Route("/", landing_page),
                Route("/health", health_check),
                Route("/stats", stats_endpoint),
                # REST API for thin stdio client
                Route("/api/interact", api_interact, methods=["POST"]),
                Route("/api/media", api_send_media, methods=["POST"]),
                Route("/api/file", api_get_file, methods=["GET"]),
                Route("/api/poll", api_poll, methods=["GET"]),
                Route("/api/messages", api_messages, methods=["GET"]),
                # MCP streamable HTTP
                Route("/mcp", mcp_app, methods=["GET", "POST", "DELETE"]),
                Route("/mcp/{path:path}", mcp_app, methods=["GET", "POST", "DELETE"]),
            ],
            lifespan=combined_lifespan,
            middleware=[
                Middleware(TrustedHostMiddleware, allowed_hosts=["*"]),
                Middleware(AuthMiddleware),
            ],
        )
        
        uvicorn.run(starlette_app, host=args.host, port=args.port)
    else:
        # Stdio mode - add lifespan for client manager initialization
        import asyncio
        
        @contextlib.asynccontextmanager
        async def stdio_lifespan(server):
            """Initialize client manager for stdio transport."""
            await init_manager()
            
            # Set up context from environment variables
            token = os.environ.get("TELEGRAM_BOT_TOKEN")
            chat_id_str = os.environ.get("TELEGRAM_CHAT_ID")
            agent_id = os.environ.get("TELEGRAM_AGENT_ID", "default")
            
            if not token:
                raise ValueError("TELEGRAM_BOT_TOKEN environment variable is required")
            
            manager = get_manager()
            base_context = await manager.get_or_create_client(token)
            chat_id = int(chat_id_str) if chat_id_str else None
            
            # Create full context with chat_id and agent_id
            full_context = ClientContext(
                token=base_context.token,
                chat_id=chat_id,
                agent_id=agent_id,
                client=base_context.client,
                response_manager=base_context.response_manager,
                message_store=base_context.message_store,
            )
            
            # Use simple module-level storage for stdio mode
            set_stdio_context(full_context)
            
            try:
                yield
            finally:
                clear_stdio_context()
                await shutdown_manager()
        
        mcp.settings.lifespan = stdio_lifespan
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

