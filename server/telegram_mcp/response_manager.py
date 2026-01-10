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
    - Thread-safe via asyncio single-threaded event loop
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Optional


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
    """
    request_id: str
    chat_id: int
    agent_id: str
    future: asyncio.Future
    message_id: Optional[int] = None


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
    
    def __init__(self, default_timeout: float = 300.0):
        """
        Initialize the ResponseManager.
        
        Args:
            default_timeout: Default timeout in seconds for waiting on replies.
                            Defaults to 300 seconds (5 minutes).
        """
        self._pending: dict[str, PendingRequest] = {}
        self._chat_agent_pending: dict[tuple[int, str], list[str]] = {}
        self._message_to_agent: dict[tuple[int, int], str] = {}  # (chat_id, message_id) -> agent_id
        self._choices: dict[str, list[str]] = {}  # request_id -> choices for mapping
        self._default_timeout = default_timeout
    
    def store_choices(self, request_id: str, choices: list[str]) -> None:
        """Store choices for a request (used when polling for response)."""
        if choices:
            self._choices[request_id] = choices
    
    def get_choices(self, request_id: str) -> list[str] | None:
        """Get stored choices for a request."""
        return self._choices.get(request_id)
    
    def get_pending(self, request_id: str) -> PendingRequest | None:
        """Get a pending request by ID."""
        return self._pending.get(request_id)
    
    async def create_pending(
        self, chat_id: int, agent_id: str = "default"
    ) -> tuple[str, asyncio.Future]:
        """
        Create a new pending request for a chat and agent.
        
        Args:
            chat_id: The Telegram chat ID where the question will be sent
            agent_id: Identifier for the agent making the request
            
        Returns:
            Tuple of (request_id, future) where:
                - request_id: Unique ID to track this request
                - future: Asyncio Future that will contain the reply
        """
        request_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        
        pending = PendingRequest(
            request_id=request_id,
            chat_id=chat_id,
            agent_id=agent_id,
            future=future,
        )
        
        self._pending[request_id] = pending
        
        key = (chat_id, agent_id)
        if key not in self._chat_agent_pending:
            self._chat_agent_pending[key] = []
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
            self._message_to_agent[(pending.chat_id, message_id)] = pending.agent_id
    
    def get_agent_for_message(self, chat_id: int, message_id: int) -> str | None:
        """Get the agent_id that sent a specific message."""
        return self._message_to_agent.get((chat_id, message_id))
    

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
    
    def resolve(self, chat_id: int, reply_text: str, agent_id: str = "default") -> bool:
        """
        Resolve the oldest pending request for a chat and agent with a reply.
        
        Uses FIFO ordering: the oldest pending request for this chat/agent gets resolved.
        
        Args:
            chat_id: The Telegram chat ID the reply came from
            reply_text: The text of the user's reply
            agent_id: The agent ID to resolve for
            
        Returns:
            True if a pending request was resolved, False if none found
        """
        key = (chat_id, agent_id)
        if key not in self._chat_agent_pending or not self._chat_agent_pending[key]:
            return False
        
        request_id = self._chat_agent_pending[key][0]
        
        if request_id not in self._pending:
            self._chat_agent_pending[key].pop(0)
            return self.resolve(chat_id, reply_text, agent_id)
        
        pending = self._pending[request_id]
        
        if not pending.future.done():
            pending.future.set_result(reply_text)
            return True
        
        return False
    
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
    
    def has_pending(self, chat_id: int, agent_id: str = "default") -> bool:
        """Check if a chat/agent has any pending requests."""
        key = (chat_id, agent_id)
        return key in self._chat_agent_pending and len(self._chat_agent_pending[key]) > 0
    
    def get_pending_agent_ids(self, chat_id: int) -> list[str]:
        """Get all agent IDs with pending requests for a chat."""
        return [
            agent_id for (cid, agent_id) in self._chat_agent_pending.keys()
            if cid == chat_id and self._chat_agent_pending[(cid, agent_id)]
        ]
    
    def pending_count(self) -> int:
        """Get total number of pending requests across all chats."""
        return len(self._pending)
