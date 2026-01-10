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
            context = await manager.get_or_create_client(token)
            chat_id = int(chat_id_str) if chat_id_str else None
            
            # Set global context for all tool calls
            set_current_context(context, chat_id, agent_id)
            set_global_headers(chat_id, agent_id)
            
            try:
                yield
            finally:
                clear_current_context()
                clear_global_headers()
                await shutdown_manager()
        
        mcp.settings.lifespan = stdio_lifespan
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

