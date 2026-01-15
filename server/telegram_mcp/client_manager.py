"""
Multi-tenant Telegram Client Manager.

Manages multiple TelegramClient instances, one per bot token.
Enables serving multiple users with different Telegram bots.
"""

import asyncio
import logging
from contextvars import ContextVar
from typing import NamedTuple

from telegram_mcp.message_store import MessageStore
from telegram_mcp.response_manager import ResponseManager
from telegram_mcp.telegram_client import TelegramClient

logger = logging.getLogger(__name__)


class ClientContext(NamedTuple):
    """Context for current request's Telegram client."""
    token: str
    chat_id: int | None
    agent_id: str
    client: TelegramClient
    response_manager: ResponseManager
    message_store: MessageStore
    project_name: str | None = None  # Project/repo name for display
    session_name: str | None = None  # Task/session context for display


# Context variable to store per-request client info
_current_context: ContextVar[ClientContext | None] = ContextVar("telegram_context", default=None)

# Task-scoped header storage for stateless mode (contextvars don't work across anyio task boundaries)
# Key: id of the root task that set the headers, Value: headers dict
_task_headers: dict[int, dict[str, str | int | None]] = {}
_current_task_id: ContextVar[int | None] = ContextVar("current_task_id", default=None)

# Simple module-level context for stdio mode (persists across all tasks)
_stdio_context: ClientContext | None = None


# How often to run cleanup (5 minutes)
CLEANUP_INTERVAL = 300


class TelegramClientManager:
    """
    Manages multiple TelegramClient instances for multi-tenant support.
    
    Each unique bot token gets its own client instance that is lazily
    initialized and cached for reuse across requests.
    
    Includes automatic cleanup of expired pending requests.
    """
    
    def __init__(self):
        self._clients: dict[str, ClientContext] = {}
        self._lock = asyncio.Lock()
        self._cleanup_task: asyncio.Task | None = None
    
    async def get_or_create_client(self, token: str) -> ClientContext:
        """
        Get existing client for token or create a new one.
        
        Args:
            token: Telegram bot token
            
        Returns:
            ClientContext with client and related managers
        """
        async with self._lock:
            if token in self._clients:
                return self._clients[token]
            
            logger.info(f"Creating new TelegramClient for token ...{token[-10:]}")
            
            response_manager = ResponseManager(default_timeout=0)
            message_store = MessageStore(max_per_chat=100)
            client = TelegramClient(
                token=token,
                response_manager=response_manager,
                message_store=message_store,
            )
            
            await client.start()
            
            context = ClientContext(
                token=token,
                chat_id=None,
                agent_id="default",
                client=client,
                response_manager=response_manager,
                message_store=message_store,
            )
            
            self._clients[token] = context
            logger.info(f"TelegramClient started for token ...{token[-10:]}")
            
            return context
    
    def start_cleanup_task(self) -> None:
        """Start the periodic cleanup task."""
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(
                self._cleanup_loop(),
                name="response_cleanup"
            )
            logger.info("Started periodic cleanup task")
    
    async def _cleanup_loop(self) -> None:
        """Periodically clean up expired pending requests."""
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL)
                
                # Run cleanup for all clients
                for context in self._clients.values():
                    try:
                        context.response_manager.cleanup_expired()
                    except Exception as e:
                        logger.error(f"Cleanup error: {e}")
                        
            except asyncio.CancelledError:
                logger.info("Cleanup task cancelled")
                break
            except Exception as e:
                logger.error(f"Unexpected error in cleanup loop: {e}")
    
    async def shutdown_all(self) -> None:
        """Stop all managed clients and cleanup task."""
        # Cancel cleanup task first
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self._cleanup_task = None
        
        async with self._lock:
            for token, context in self._clients.items():
                try:
                    await context.client.stop()
                    logger.info(f"Stopped client for token ...{token[-10:]}")
                except Exception as e:
                    logger.error(f"Error stopping client: {e}")
            self._clients.clear()
    
    def get_active_tokens(self) -> list[str]:
        """Get list of active bot tokens (masked)."""
        return [f"...{t[-10:]}" for t in self._clients.keys()]


# Global manager instance
_manager: TelegramClientManager | None = None


def get_manager() -> TelegramClientManager:
    """Get the global client manager instance."""
    global _manager
    if _manager is None:
        _manager = TelegramClientManager()
    return _manager


async def init_manager() -> None:
    """Initialize the client manager and start shared bot if configured."""
    import os
    global _manager
    _manager = TelegramClientManager()
    logger.info("TelegramClientManager initialized")
    
    # Start shared bot if TELEGRAM_BOT_TOKEN is set
    shared_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if shared_token:
        logger.info("Starting shared bot from TELEGRAM_BOT_TOKEN...")
        await _manager.get_or_create_client(shared_token)
        logger.info("Shared bot started and polling")
    
    # Start periodic cleanup task
    _manager.start_cleanup_task()


async def shutdown_manager() -> None:
    """Shutdown the client manager and all clients."""
    global _manager
    if _manager:
        await _manager.shutdown_all()
        _manager = None
    logger.info("TelegramClientManager shutdown complete")


def set_current_context(
    context: ClientContext, 
    chat_id: int | None = None,
    agent_id: str | None = None,
) -> None:
    """Set the current request's client context."""
    if chat_id is not None or agent_id is not None:
        context = ClientContext(
            token=context.token,
            chat_id=chat_id if chat_id is not None else context.chat_id,
            agent_id=agent_id if agent_id is not None else context.agent_id,
            client=context.client,
            response_manager=context.response_manager,
            message_store=context.message_store,
        )
    _current_context.set(context)


def get_current_context() -> ClientContext | None:
    """Get the current request's client context."""
    return _current_context.get()


def clear_current_context() -> None:
    """Clear the current request's client context."""
    _current_context.set(None)


def set_stdio_context(context: ClientContext) -> None:
    """Set the stdio context (module-level, persists across all tasks)."""
    global _stdio_context
    _stdio_context = context


def get_stdio_context() -> ClientContext | None:
    """Get the stdio context."""
    return _stdio_context


def clear_stdio_context() -> None:
    """Clear the stdio context."""
    global _stdio_context
    _stdio_context = None


def set_global_headers(
    chat_id: int | None = None,
    agent_id: str | None = None,
    agent_name: str | None = None,
    session_name: str | None = None,
) -> None:
    """Set headers for current request (task-scoped)."""
    import asyncio
    task_id = id(asyncio.current_task())
    _current_task_id.set(task_id)
    _task_headers[task_id] = {
        "chat_id": chat_id,
        "agent_id": agent_id or "default",
        "agent_name": agent_name,
        "session_name": session_name,
    }


def get_global_headers() -> dict[str, str | int | None]:
    """Get headers for current request. Raises if not found."""
    task_id = _current_task_id.get()
    if task_id is None or task_id not in _task_headers:
        raise RuntimeError("No headers set for current request. Middleware not called?")
    return _task_headers[task_id]


def clear_global_headers() -> None:
    """Clear headers for current request."""
    import asyncio
    task_id = _current_task_id.get()
    if task_id and task_id in _task_headers:
        del _task_headers[task_id]
    _current_task_id.set(None)
    
    # Cleanup stale entries
    all_tasks = asyncio.all_tasks()
    active_task_ids = {id(t) for t in all_tasks}
    for tid in list(_task_headers.keys()):
        if tid not in active_task_ids:
            del _task_headers[tid]
