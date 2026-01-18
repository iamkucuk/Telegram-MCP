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
from telegram_mcp import metrics


class AuthMiddleware(BaseHTTPMiddleware):
    """Middleware to extract auth headers and initialize per-request client."""
    
    async def dispatch(self, request, call_next):
        import time
        start_time = time.time()
        
        # Token from header OR fallback to server's shared bot token
        token = request.headers.get("X-Telegram-Token") or os.environ.get("TELEGRAM_BOT_TOKEN")
        chat_id = request.headers.get("X-Chat-Id")
        agent_id = request.headers.get("X-Agent-Id", "default")
        agent_name = request.headers.get("X-Agent-Name")  # Human-friendly agent name
        session_name = request.headers.get("X-Session-Name")  # Task/session context
        
        if token:
            try:
                manager = get_manager()
                context = await manager.get_or_create_client(token)
                chat_id_int = int(chat_id) if chat_id else None
                set_current_context(context, chat_id_int, agent_id)
                # Also set global headers for stateless mode (anyio task boundary workaround)
                set_global_headers(chat_id_int, agent_id, agent_name, session_name)
                # Track analytics
                if chat_id_int and request.url.path.startswith("/mcp"):
                    get_analytics().track_request(chat_id_int)
            except Exception as e:
                logging.getLogger(__name__).error(f"Auth middleware error: {e}")
        
        try:
            response = await call_next(request)
            # Track Prometheus metrics
            duration = time.time() - start_time
            endpoint = request.url.path
            metrics.track_request(endpoint, request.method, response.status_code, duration)
            return response
        finally:
            clear_current_context()
            clear_global_headers()


async def health_check(request):
    """Health check endpoint for monitoring."""
    # Get pending request count for all clients
    manager = get_manager()
    pending_count = 0
    for context in manager._clients.values():
        pending_count += context.response_manager.pending_count()
    
    return JSONResponse({
        "status": "healthy",
        "service": "telegram-mcp-server",
        "pending_requests": pending_count,
    })


async def stats_endpoint(request):
    """Analytics stats endpoint (internal only)."""
    # Restrict to internal Docker network or localhost
    if not _is_internal_request(request):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    
    # Also update Prometheus gauges from analytics
    stats = get_analytics().get_stats()
    metrics.update_user_metrics(stats["unique_users"], stats["total_requests"])
    return JSONResponse(stats)


async def metrics_endpoint(request):
    """Prometheus metrics endpoint for scraping (internal only)."""
    from starlette.responses import Response
    
    # Restrict to internal Docker network or localhost
    if not _is_internal_request(request):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    
    # Update gauges from analytics
    stats = get_analytics().get_stats()
    metrics.update_user_metrics(stats["unique_users"], stats["total_requests"])
    return Response(content=metrics.get_metrics(), media_type=metrics.get_content_type())


def _is_internal_request(request) -> bool:
    """
    Check if request is from internal Docker network (not forwarded from outside).
    
    Returns True ONLY if:
    - Request is from localhost (health checks)
    - Request has NO X-Forwarded-For header (direct internal access)
    
    If X-Forwarded-For exists, the request came through Nginx from outside.
    """
    # Check for forwarding headers - if present, request is from outside
    forwarded_for = request.headers.get("X-Forwarded-For")
    real_ip = request.headers.get("X-Real-IP")
    
    # If forwarded headers exist, request came through Nginx = external
    if forwarded_for or real_ip:
        return False
    
    # No forwarding headers = direct internal access
    client_ip = request.client.host if request.client else ""
    if not client_ip:
        return False
    
    # Allow localhost (health checks from Docker)
    if client_ip in ("127.0.0.1", "::1", "localhost"):
        return True
    
    # Allow Docker internal networks (only if NOT forwarded)
    if client_ip.startswith("172.") or client_ip.startswith("10.") or client_ip.startswith("192.168."):
        return True
    
    return False


async def debug_cleanup(request):
    """
    Manually trigger cleanup of expired pending requests.
    Useful for debugging and maintenance.
    
    GET /debug/cleanup
    """
    manager = get_manager()
    total_cleaned = 0
    sessions_cleaned = 0
    
    for context in manager._clients.values():
        cleaned = context.response_manager.cleanup_expired()
        sessions_cleaned += context.response_manager.cleanup_expired_sessions()
        total_cleaned += cleaned
    
    return JSONResponse({
        "cleaned": total_cleaned,
        "sessions_cleaned": sessions_cleaned,
        "status": "ok",
    })


# ============================================================================
# REST API Endpoints (for thin stdio client)
# ============================================================================

async def api_interact(request):
    """
    REST API endpoint for sending messages/media via Telegram.
    
    POST /api/interact
    Headers: X-Chat-Id (required)
    Body: {
        "message": "text",           # Optional if media_url provided
        "wait_for_reply": false,
        "choices": [...],
        "media_type": "photo",       # Optional: photo, video, audio, document
        "media_url": "https://..."   # Optional: URL to send
    }
    
    Returns:
        - If wait_for_reply=False: {"reply": null, "message_id": 123}
        - If wait_for_reply=True: {"request_id": "xxx", "message_id": 123}
          Then poll /api/poll?request_id=xxx until reply is received.
    """
    import os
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
    agent_name = request.headers.get("X-Agent-Name")
    session_name = request.headers.get("X-Session-Name")
    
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
    media_type = body.get("media_type")
    media_url = body.get("media_url")
    media_data = body.get("media_data")  # base64 encoded file
    media_filename = body.get("media_filename")
    
    if not message and not media_url and not media_data:
        return JSONResponse({"error": "message, media_url, or media_data required"}, status_code=400)
    
    if media_type and media_type not in ["photo", "video", "audio", "document"]:
        return JSONResponse({"error": "media_type must be: photo, video, audio, document"}, status_code=400)
    
    wait_for_reply = body.get("wait_for_reply", False)
    choices = body.get("choices")
    
    # Get or create client
    manager = get_manager()
    base_context = await manager.get_or_create_client(token)
    
    # Create context with user's chat_id and display info
    ctx = ClientContext(
        token=token,
        chat_id=chat_id,
        agent_id=agent_id,
        client=base_context.client,
        response_manager=base_context.response_manager,
        message_store=base_context.message_store,
        project_name=agent_name,
        session_name=session_name,
    )
    
    sent_message_id = None
    request_id = None
    resolved_choices = []
    temp_file_path = None
    
    try:
        # Handle base64 file upload
        if media_data:
            import base64
            import tempfile
            
            # Decode and save to temp file
            file_bytes = base64.b64decode(media_data)
            suffix = ""
            if media_filename:
                suffix = os.path.splitext(media_filename)[1]
            
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
                f.write(file_bytes)
                temp_file_path = f.name
            
            # Use file path for sending
            media_url = temp_file_path
        
        # Send media if provided
        if media_url:
            # For local files, we need to open them
            if temp_file_path or (media_url and os.path.exists(media_url)):
                file_to_send = open(media_url, "rb")
            else:
                file_to_send = media_url  # URL string
            
            # If waiting for reply, append waiting indicator to caption
            caption = message or ""
            if wait_for_reply:
                if caption:
                    caption += "\n\n⏳ Waiting for your reply..."
                else:
                    caption = "⏳ Waiting for your reply..."
            
            # Create pending request BEFORE sending if waiting
            if wait_for_reply:
                request_id, _ = await ctx.response_manager.create_pending(chat_id, agent_id)
            
            try:
                if media_type == "photo":
                    sent_message_id = await ctx.client.send_photo(chat_id, file_to_send, caption if caption else None)
                elif media_type == "video":
                    sent_message_id = await ctx.client.send_video(chat_id, file_to_send, caption if caption else None)
                elif media_type == "audio":
                    sent_message_id = await ctx.client.send_audio(chat_id, file_to_send, caption if caption else None)
                elif media_type == "document":
                    sent_message_id = await ctx.client.send_document(chat_id, file_to_send, caption if caption else None)
                else:
                    # Default to document if no type specified
                    sent_message_id = await ctx.client.send_document(chat_id, file_to_send, caption if caption else None)
            finally:
                # Close file handle if we opened one
                if hasattr(file_to_send, 'close'):
                    file_to_send.close()
            
            # Link message ID to pending request for reply routing
            if wait_for_reply and request_id:
                ctx.response_manager.set_message_id(request_id, sent_message_id)
        else:
            # Text-only message
            from telegram_mcp.server import send_message
            sent_message_id, request_id, resolved_choices = await send_message(
                ctx, message, choices, wait_for_reply
            )
    except RuntimeError as e:
        error_msg = str(e)
        if "Maximum" in error_msg and "pending requests" in error_msg:
            # Max pending limit reached - return 429 Too Many Requests
            return JSONResponse({"error": error_msg}, status_code=429)
        return JSONResponse({"error": error_msg}, status_code=500)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        # Clean up temp file
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.unlink(temp_file_path)
            except Exception:
                pass
    
    # If waiting for reply, return request_id for polling
    if wait_for_reply and request_id:
        ctx.response_manager.store_choices(request_id, resolved_choices)
        return JSONResponse({
            "status": "pending",
            "request_id": request_id,
            "message_id": sent_message_id,
        })
    
    
    return JSONResponse({"reply": None, "message_id": sent_message_id})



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
    
    # Refresh the waiting session (keeps it alive)
    if pending.project_name and pending.session_name:
        base_context.response_manager.refresh_waiting_session(
            chat_id, pending.project_name, pending.session_name
        )
    
    # Check if the future is already resolved
    if pending.future.done():
        try:
            raw_reply = pending.future.result()
            choices = base_context.response_manager.get_choices(request_id)
            reply = _map_choice_index(raw_reply, choices)
            # Remove waiting session and pending request
            base_context.response_manager.remove_waiting_session_by_request_id(request_id)
            base_context.response_manager._cleanup(request_id)
            return JSONResponse({"status": "completed", "reply": reply})
        except asyncio.TimeoutError as e:
            # Request expired via TTL - clean up and return friendly status
            base_context.response_manager.remove_waiting_session_by_request_id(request_id)
            base_context.response_manager._cleanup(request_id)
            return JSONResponse({
                "status": "expired",
                "message": str(e) or "Request expired"
            })
        except asyncio.CancelledError as e:
            # Request was cancelled - clean up and return friendly status
            base_context.response_manager.remove_waiting_session_by_request_id(request_id)
            base_context.response_manager._cleanup(request_id)
            return JSONResponse({
                "status": "cancelled",
                "message": str(e) or "Request cancelled"
            })
        except Exception as e:
            # Unexpected error
            base_context.response_manager.remove_waiting_session_by_request_id(request_id)
            base_context.response_manager._cleanup(request_id)
            return JSONResponse({"error": str(e)}, status_code=500)
    
    # Wait a bit for a response (30s max, proxy-friendly)
    import asyncio
    try:
        raw_reply = await asyncio.wait_for(asyncio.shield(pending.future), timeout=30.0)
        choices = base_context.response_manager.get_choices(request_id)
        reply = _map_choice_index(raw_reply, choices)
        base_context.response_manager.remove_waiting_session_by_request_id(request_id)
        base_context.response_manager._cleanup(request_id)
        return JSONResponse({"status": "completed", "reply": reply})
    except asyncio.TimeoutError:
        # Still pending, client should poll again
        return JSONResponse({"status": "pending"})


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
                Route("/metrics", metrics_endpoint),
                Route("/stats", stats_endpoint),
                Route("/debug/cleanup", debug_cleanup, methods=["GET", "POST"]),
                # REST API for thin stdio client
                Route("/api/interact", api_interact, methods=["POST"]),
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

