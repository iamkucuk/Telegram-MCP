"""
Response Manager - Handles correlation between ask_user requests and Telegram replies.

This module implements the core blocking mechanism:
1. When ask_user is called, a Future is created and stored with a unique request_id
2. When a Telegram message arrives, it resolves the matching Future
3. The ask_user call then returns with the user's reply

Design Notes:
    - Uses asyncio.Future for non-blocking wait
    - Request IDs are UUIDs to avoid collisions
    - Supports timeout to prevent indefinite blocking
    - TTL-based expiration prevents orphaned requests from accumulating
    - Thread-safe via asyncio single-threaded event loop
"""

import asyncio
import logging
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# Default TTL for pending requests (configurable via env, default 1 hour)
DEFAULT_REQUEST_TTL = int(os.environ.get("TELEGRAM_REQUEST_TTL", "3600"))

# Maximum pending requests per (chat_id, agent_id) pair
MAX_PENDING_PER_KEY = int(os.environ.get("TELEGRAM_MAX_PENDING_PER_KEY", "10"))

# Alert threshold for cleanup - logs error if more than this many cleaned
CLEANUP_ALERT_THRESHOLD = int(os.environ.get("TELEGRAM_CLEANUP_ALERT_THRESHOLD", "10"))


@dataclass
class PendingRequest:
    """
    Represents a pending ask_user request waiting for a reply.
    
    Attributes:
        request_id: Unique identifier for this request
        chat_id: Telegram chat ID where the question was sent
        agent_id: Identifier for the agent making the request
        future: Asyncio Future that will be resolved with the reply
        message_id: Telegram message ID of the sent question (for reply detection)
        created_at: Unix timestamp when the request was created (for TTL expiration)
        project_name: User-friendly project name for display
        session_name: Task/session context for display
    """
    request_id: str
    chat_id: int
    agent_id: str
    future: asyncio.Future
    message_id: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    project_name: Optional[str] = None
    session_name: Optional[str] = None


@dataclass
class WaitingSession:
    """
    Represents an active waiting session for user display.
    
    This tracks sessions where an AI agent is actively waiting for a reply,
    with last_poll timestamp to track active polling.
    
    Attributes:
        chat_id: Telegram chat ID
        project_name: User-friendly project name
        session_name: Task/session context
        request_id: The pending request ID
        message_id: Message ID user should reply to
        created_at: When the session started waiting
        last_poll: Last time client polled for reply (used for expiry)
    """
    chat_id: int
    project_name: str
    session_name: str
    request_id: str
    message_id: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    last_poll: float = field(default_factory=time.time)


# Expiry time for waiting sessions (6 minutes)
WAITING_SESSION_EXPIRY = 360


class ResponseManager:
    """
    Manages the correlation between outgoing questions and incoming replies.
    
    This is the core component enabling blocking tool calls. It maintains a registry
    of pending requests, each associated with an asyncio.Future that blocks until
    the corresponding reply arrives from Telegram.
    
    Attributes:
        _pending: Dict mapping request_id to PendingRequest
        _chat_agent_pending: Dict mapping (chat_id, agent_id) to list of request_ids
        _default_timeout: Default timeout in seconds for ask_user calls
    
    Example:
        manager = ResponseManager()
        
        # In ask_user tool:
        request_id, future = await manager.create_pending(chat_id)
        # ... send telegram message ...
        reply = await manager.wait_for_response(request_id, timeout=60)
        
        # In telegram listener:
        manager.resolve(chat_id, "user's reply text")
    """
    
    def __init__(self, default_timeout: float = 300.0, request_ttl: float = DEFAULT_REQUEST_TTL):
        """
        Initialize the ResponseManager.
        
        Args:
            default_timeout: Default timeout in seconds for waiting on replies.
                            Defaults to 300 seconds (5 minutes).
            request_ttl: Time-to-live for pending requests in seconds.
                        Requests older than this are automatically expired.
                        Defaults to 3600 seconds (1 hour).
        """
        self._pending: dict[str, PendingRequest] = {}
        self._chat_agent_pending: dict[tuple[int, str], deque[str]] = {}  # Using deque for O(1) popleft
        self._message_to_agent: dict[tuple[int, int], str] = {}  # (chat_id, message_id) -> request_id
        self._choices: dict[str, list[str]] = {}  # request_id -> choices for mapping
        self._waiting_sessions: dict[str, WaitingSession] = {}  # "chat_id:project:session" -> WaitingSession
        self._default_timeout = default_timeout
        self._request_ttl = request_ttl
        self._max_pending_per_key = MAX_PENDING_PER_KEY
    
    def store_choices(self, request_id: str, choices: list[str]) -> None:
        """Store choices for a request (used when polling for response)."""
        if choices:
            self._choices[request_id] = choices
    
    def get_choices(self, request_id: str) -> list[str] | None:
        """Get stored choices for a request."""
        return self._choices.get(request_id)
    
    def get_pending(self, request_id: str) -> PendingRequest | None:
        """
        Get a pending request by ID.
        
        Also checks for expiration and cleans up if expired.
        """
        pending = self._pending.get(request_id)
        if pending is None:
            return None
        
        # Recovery: check if expired
        if self.is_expired(request_id):
            logger.warning(f"get_pending() found expired request {request_id}, cleaning up")
            if not pending.future.done():
                pending.future.set_exception(
                    asyncio.TimeoutError(f"Request expired after {self._request_ttl}s TTL")
                )
            self._cleanup(request_id)
            return None
        
        return pending
    
    def _cleanup_stale_for_key(self, key: tuple[int, str]) -> int:
        """
        Clean up stale entries for a specific (chat_id, agent_id) key.
        
        This is a recovery mechanism that runs before adding new pending requests.
        
        Returns:
            Number of stale entries cleaned
        """
        if key not in self._chat_agent_pending:
            return 0
        
        cleaned = 0
        request_ids = self._chat_agent_pending[key]
        valid_ids = []
        
        for request_id in request_ids:
            pending = self._pending.get(request_id)
            
            # Case 1: Orphaned - in queue but not in _pending dict
            if pending is None:
                logger.warning(f"Recovery: orphaned request_id {request_id} for key {key}")
                cleaned += 1
                continue
            
            # Case 2: Expired - older than TTL
            if (time.time() - pending.created_at) > self._request_ttl:
                logger.warning(f"Recovery: expired request_id {request_id} for key {key}")
                if not pending.future.done():
                    pending.future.set_exception(
                        asyncio.TimeoutError(f"Request expired after {self._request_ttl}s TTL")
                    )
                del self._pending[request_id]
                cleaned += 1
                continue
            
            # Case 3: Future already done but not cleaned up
            if pending.future.done():
                logger.warning(f"Recovery: completed but not cleaned request_id {request_id}")
                del self._pending[request_id]
                cleaned += 1
                continue
            
            # Valid request
            valid_ids.append(request_id)
        
        # Update the queue with only valid entries (as deque)
        if valid_ids:
            self._chat_agent_pending[key] = deque(valid_ids)
        elif key in self._chat_agent_pending:
            del self._chat_agent_pending[key]
        
        if cleaned > 0:
            logger.info(f"Recovery: cleaned {cleaned} stale entries for key {key}")
        
        return cleaned
    
    async def create_pending(
        self, chat_id: int, agent_id: str = "default",
        project_name: str | None = None, session_name: str | None = None,
    ) -> tuple[str, asyncio.Future]:
        """
        Create a new pending request for a chat and agent.
        
        Also performs recovery by cleaning up any stale entries for this chat/agent.
        
        Args:
            chat_id: The Telegram chat ID where the question will be sent
            agent_id: Identifier for the agent making the request
            project_name: User-friendly project name for display
            session_name: Task/session context for display
            
        Returns:
            Tuple of (request_id, future) where:
                - request_id: Unique ID to track this request
                - future: Asyncio Future that will contain the reply
                
        Raises:
            RuntimeError: If max pending requests limit is reached for this chat/agent
        """
        # Recovery: clean up stale entries for this key before adding new
        key = (chat_id, agent_id)
        self._cleanup_stale_for_key(key)
        
        # Check max pending limit AFTER cleanup
        if key in self._chat_agent_pending:
            if len(self._chat_agent_pending[key]) >= self._max_pending_per_key:
                raise RuntimeError(
                    f"Maximum {self._max_pending_per_key} pending requests per chat/agent. "
                    "Please wait for existing requests to complete."
                )
        
        request_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        
        pending = PendingRequest(
            request_id=request_id,
            chat_id=chat_id,
            agent_id=agent_id,
            future=future,
            project_name=project_name,
            session_name=session_name,
        )
        
        self._pending[request_id] = pending
        
        if key not in self._chat_agent_pending:
            self._chat_agent_pending[key] = deque()
        self._chat_agent_pending[key].append(request_id)
        
        return request_id, future
    
    def set_message_id(self, request_id: str, message_id: int) -> None:
        """
        Associate a sent Telegram message ID with a pending request.
        
        Also stores a mapping from (chat_id, message_id) to agent_id
        for reply-to-message routing.
        
        Args:
            request_id: The request ID returned by create_pending
            message_id: The Telegram message ID of the sent question
        """
        if request_id in self._pending:
            pending = self._pending[request_id]
            pending.message_id = message_id
            # Store mapping for reply-to routing
            self._message_to_agent[(pending.chat_id, message_id)] = request_id
    
    def get_agent_for_message(self, chat_id: int, message_id: int) -> str | None:
        """Get the agent_id that sent a specific message."""
        request_id = self._message_to_agent.get((chat_id, message_id))
        if request_id and request_id in self._pending:
            return self._pending[request_id].agent_id
        return None
    
    def resolve_by_message_id(self, chat_id: int, message_id: int, reply_text: str) -> bool:
        """
        Resolve the pending request that owns a specific message_id.
        
        This is the most accurate routing: replies go directly to the request
        that sent the original message, not just any request from that agent.
        
        Args:
            chat_id: The Telegram chat ID
            message_id: The message ID the user replied to
            reply_text: The text of the user's reply
            
        Returns:
            True if a pending request was resolved, False if none found
        """
        request_id = self._message_to_agent.get((chat_id, message_id))
        if not request_id:
            return False
        
        if request_id not in self._pending:
            # Orphaned entry - clean it up
            del self._message_to_agent[(chat_id, message_id)]
            return False
        
        pending = self._pending[request_id]
        
        # Check if request is expired
        if (time.time() - pending.created_at) > self._request_ttl:
            logger.warning(f"resolve_by_message_id: request {request_id} expired")
            if not pending.future.done():
                pending.future.set_exception(
                    asyncio.TimeoutError(f"Request expired after {self._request_ttl}s TTL")
                )
            self._cleanup(request_id)
            return False
        
        # Check if already resolved
        if pending.future.done():
            logger.warning(f"resolve_by_message_id: request {request_id} already done")
            self._cleanup(request_id)
            return False
        
        # Resolve it!
        pending.future.set_result(reply_text)
        logger.info(f"Resolved by message_id: chat={chat_id}, msg={message_id}, request={request_id[:8]}...")
        return True
    

    async def wait_for_response(
        self, 
        request_id: str, 
        timeout: Optional[float] = None
    ) -> str:
        """
        Wait for a response to a pending request.
        
        Args:
            request_id: The request ID to wait for
            timeout: Timeout in seconds. If 0 or negative, waits indefinitely.
                    Uses default_timeout if None.
            
        Returns:
            The user's reply text
            
        Raises:
            asyncio.TimeoutError: If no reply received within timeout
            KeyError: If request_id is not found
        """
        if request_id not in self._pending:
            raise KeyError(f"No pending request with id: {request_id}")
        
        pending = self._pending[request_id]
        effective_timeout = timeout if timeout is not None else self._default_timeout
        
        try:
            if effective_timeout <= 0:
                result = await pending.future
            else:
                result = await asyncio.wait_for(pending.future, timeout=effective_timeout)
            return result
        finally:
            self._cleanup(request_id)
    
    def resolve(self, chat_id: int, reply_text: str, agent_id: str = "default", _retry_count: int = 0) -> bool:
        """
        Resolve the oldest pending request for a chat and agent with a reply.
        
        Uses FIFO ordering: the oldest pending request for this chat/agent gets resolved.
        
        Self-healing: automatically cleans up stale, expired, or completed entries
        and retries to find a valid pending request.
        
        Args:
            chat_id: The Telegram chat ID the reply came from
            reply_text: The text of the user's reply
            agent_id: The agent ID to resolve for
            _retry_count: Internal counter to prevent infinite loops (max 10 retries)
            
        Returns:
            True if a pending request was resolved, False if none found
        """
        # Prevent infinite loops in case of severe corruption
        if _retry_count >= 10:
            logger.error(f"resolve() max retries reached for chat_id={chat_id}, agent_id={agent_id}")
            return False
        
        key = (chat_id, agent_id)
        if key not in self._chat_agent_pending or not self._chat_agent_pending[key]:
            return False
        
        request_id = self._chat_agent_pending[key][0]
        
        # Recovery Case 1: Orphaned entry (in queue but not in _pending dict)
        if request_id not in self._pending:
            logger.warning(f"Recovery: orphaned request_id {request_id}, removing from queue")
            self._chat_agent_pending[key].popleft()
            if not self._chat_agent_pending[key]:
                del self._chat_agent_pending[key]
            return self.resolve(chat_id, reply_text, agent_id, _retry_count + 1)
        
        pending = self._pending[request_id]
        
        # Recovery Case 2: Expired request
        if (time.time() - pending.created_at) > self._request_ttl:
            logger.warning(f"Recovery: expired request_id {request_id}, cleaning up")
            if not pending.future.done():
                pending.future.set_exception(
                    asyncio.TimeoutError(f"Request expired after {self._request_ttl}s TTL")
                )
            self._cleanup(request_id)
            return self.resolve(chat_id, reply_text, agent_id, _retry_count + 1)
        
        # Recovery Case 3: Future already done (cleanup wasn't called)
        if pending.future.done():
            logger.warning(f"Recovery: future already done for request_id={request_id}, cleaning up")
            self._cleanup(request_id)
            return self.resolve(chat_id, reply_text, agent_id, _retry_count + 1)
        
        # Normal case: resolve the request
        pending.future.set_result(reply_text)
        return True
    
    def cancel(self, request_id: str, reason: str = "Cancelled") -> bool:
        """
        Cancel a pending request.
        
        Args:
            request_id: The request ID to cancel
            reason: Reason for cancellation (used in exception message)
            
        Returns:
            True if request was cancelled, False if not found or already done
        """
        if request_id not in self._pending:
            return False
        
        pending = self._pending[request_id]
        
        if not pending.future.done():
            pending.future.set_exception(asyncio.CancelledError(reason))
            self._cleanup(request_id)
            return True
        
        return False
    
    def _cleanup(self, request_id: str) -> None:
        """Remove a request from all tracking structures."""
        if request_id in self._pending:
            pending = self._pending.pop(request_id)
            key = (pending.chat_id, pending.agent_id)
            
            if key in self._chat_agent_pending:
                try:
                    self._chat_agent_pending[key].remove(request_id)
                except ValueError:
                    pass
                
                if not self._chat_agent_pending[key]:
                    del self._chat_agent_pending[key]
    
    def _has_valid_pending(self, key: tuple[int, str]) -> bool:
        """
        Check if a (chat_id, agent_id) key has any valid pending requests.
        
        A request is valid if it exists in _pending, is not expired, and future is not done.
        """
        if key not in self._chat_agent_pending:
            return False
        
        for request_id in self._chat_agent_pending[key]:
            pending = self._pending.get(request_id)
            if pending is None:
                continue  # Orphaned
            if (time.time() - pending.created_at) > self._request_ttl:
                continue  # Expired
            if pending.future.done():
                continue  # Already completed
            return True  # Found a valid one
        
        return False
    
    def has_pending(self, chat_id: int, agent_id: str = "default") -> bool:
        """
        Check if a chat/agent has any valid pending requests.
        
        Filters out orphaned, expired, and completed entries.
        """
        key = (chat_id, agent_id)
        return self._has_valid_pending(key)
    
    def get_pending_agent_ids(self, chat_id: int) -> list[str]:
        """
        Get all agent IDs with valid pending requests for a chat.
        
        Filters out agents with only orphaned, expired, or completed entries.
        """
        return [
            agent_id for (cid, agent_id) in self._chat_agent_pending.keys()
            if cid == chat_id and self._has_valid_pending((cid, agent_id))
        ]
    
    def pending_count(self) -> int:
        """Get total number of pending requests across all chats."""
        return len(self._pending)
    
    def is_expired(self, request_id: str) -> bool:
        """Check if a pending request has exceeded its TTL."""
        pending = self._pending.get(request_id)
        if pending is None:
            return True
        return (time.time() - pending.created_at) > self._request_ttl
    
    # ==================== Waiting Session Management ====================
    
    def _session_key(self, chat_id: int, project_name: str, session_name: str) -> str:
        """Generate a unique key for a waiting session."""
        return f"{chat_id}:{project_name}:{session_name}"
    
    def register_waiting_session(
        self,
        chat_id: int,
        project_name: str,
        session_name: str,
        request_id: str,
        message_id: int | None = None,
    ) -> None:
        """
        Register a new waiting session when wait_for_reply is initiated.
        
        Args:
            chat_id: Telegram chat ID
            project_name: User-friendly project name
            session_name: Task/session context
            request_id: The pending request ID
            message_id: Message ID user should reply to
        """
        key = self._session_key(chat_id, project_name, session_name)
        self._waiting_sessions[key] = WaitingSession(
            chat_id=chat_id,
            project_name=project_name,
            session_name=session_name,
            request_id=request_id,
            message_id=message_id,
        )
        logger.info(f"Registered waiting session: {key}")
    
    def refresh_waiting_session(
        self,
        chat_id: int,
        project_name: str,
        session_name: str,
    ) -> bool:
        """
        Refresh the last_poll timestamp for a waiting session.
        Called on each poll request to keep the session alive.
        
        Returns:
            True if session exists and was refreshed, False if not found
        """
        key = self._session_key(chat_id, project_name, session_name)
        if key in self._waiting_sessions:
            self._waiting_sessions[key].last_poll = time.time()
            return True
        return False
    
    def remove_waiting_session(
        self,
        chat_id: int,
        project_name: str,
        session_name: str,
    ) -> bool:
        """
        Remove a waiting session when it's resolved or cancelled.
        
        Returns:
            True if session was removed, False if not found
        """
        key = self._session_key(chat_id, project_name, session_name)
        if key in self._waiting_sessions:
            del self._waiting_sessions[key]
            logger.info(f"Removed waiting session: {key}")
            return True
        return False
    
    def remove_waiting_session_by_request_id(self, request_id: str) -> bool:
        """Remove a waiting session by its request_id."""
        for key, session in list(self._waiting_sessions.items()):
            if session.request_id == request_id:
                del self._waiting_sessions[key]
                logger.info(f"Removed waiting session by request_id: {key}")
                return True
        return False
    
    def get_waiting_sessions(self, chat_id: int) -> list[WaitingSession]:
        """
        Get all active waiting sessions for a specific chat.
        
        Args:
            chat_id: Telegram chat ID
            
        Returns:
            List of WaitingSession objects for this chat
        """
        now = time.time()
        sessions = []
        for key, session in list(self._waiting_sessions.items()):
            if session.chat_id != chat_id:
                continue
            # Check if expired (no poll for 6 minutes)
            if (now - session.last_poll) > WAITING_SESSION_EXPIRY:
                del self._waiting_sessions[key]
                logger.info(f"Auto-expired waiting session: {key}")
                continue
            sessions.append(session)
        return sessions
    
    def cleanup_expired_sessions(self) -> int:
        """
        Remove waiting sessions that haven't been polled in 6 minutes.
        
        Returns:
            Number of sessions cleaned up
        """
        now = time.time()
        expired_keys = [
            key for key, session in self._waiting_sessions.items()
            if (now - session.last_poll) > WAITING_SESSION_EXPIRY
        ]
        for key in expired_keys:
            del self._waiting_sessions[key]
            logger.info(f"Expired waiting session: {key}")
        return len(expired_keys)
    
    def cleanup_expired(self) -> int:
        """
        Remove all expired pending requests.
        
        This should be called periodically to prevent orphaned requests
        from accumulating. Expired requests have their futures cancelled.
        
        Returns:
            Number of requests that were cleaned up
        """
        now = time.time()
        expired_ids = [
            req_id for req_id, pending in self._pending.items()
            if (now - pending.created_at) > self._request_ttl
        ]
        
        for request_id in expired_ids:
            pending = self._pending.get(request_id)
            if pending and not pending.future.done():
                pending.future.set_exception(
                    asyncio.TimeoutError(f"Request expired after {self._request_ttl}s TTL")
                )
            self._cleanup(request_id)
            logger.warning(f"Expired pending request: {request_id}")
        
        # Also clean up orphaned entries in _chat_agent_pending
        orphaned_count = self._cleanup_orphaned_entries()
        
        total_cleaned = len(expired_ids) + orphaned_count
        
        if total_cleaned > 0:
            logger.info(f"Cleanup: {len(expired_ids)} expired, {orphaned_count} orphaned entries removed")
        
        # Alert if cleanup count exceeds threshold - indicates potential issue
        if total_cleaned > CLEANUP_ALERT_THRESHOLD:
            logger.error(
                f"HIGH CLEANUP COUNT: {total_cleaned} requests cleaned in one cycle. "
                "This may indicate a problem with clients, connectivity, or configuration."
            )
        
        return total_cleaned
    
    def _cleanup_orphaned_entries(self) -> int:
        """
        Clean up orphaned entries in _chat_agent_pending.
        
        These are request_ids that exist in _chat_agent_pending but not in _pending.
        This can happen if cleanup wasn't called properly.
        
        Returns:
            Number of orphaned entries removed
        """
        orphaned_count = 0
        
        for key in list(self._chat_agent_pending.keys()):
            request_ids = self._chat_agent_pending[key]
            valid_ids = [rid for rid in request_ids if rid in self._pending]
            removed = len(request_ids) - len(valid_ids)
            
            if removed > 0:
                orphaned_count += removed
                if valid_ids:
                    self._chat_agent_pending[key] = valid_ids
                else:
                    del self._chat_agent_pending[key]
        
        # Clean up orphaned message mappings
        orphaned_messages = [
            key for key in self._message_to_agent.keys() 
            if not any(
                p.message_id == key[1] and p.chat_id == key[0] 
                for p in self._pending.values()
            )
        ]
        for key in orphaned_messages:
            del self._message_to_agent[key]
        
        # Clean up orphaned choices
        orphaned_choices = [
            req_id for req_id in self._choices.keys() 
            if req_id not in self._pending
        ]
        for req_id in orphaned_choices:
            del self._choices[req_id]
        
        return orphaned_count

