"""
Message Store - Manages message history for Telegram chats.

Provides storage and retrieval of messages per chat, enabling the get_messages
tool to return recent conversation history.

Design Notes:
    - In-memory storage (not persisted across restarts)
    - Configurable max messages per chat to bound memory usage
    - Thread-safe via asyncio single-threaded event loop
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


@dataclass
class StoredMessage:
    """
    A message stored in the message history.
    
    Attributes:
        message_id: Telegram message ID
        chat_id: Telegram chat ID
        text: Message text content
        direction: 'incoming' for user messages, 'outgoing' for bot messages
        timestamp: When the message was sent/received
        reply_to_message_id: ID of message this is replying to (if any)
    """
    message_id: int
    chat_id: int
    text: str
    direction: Literal["incoming", "outgoing"]
    timestamp: datetime = field(default_factory=datetime.now)
    reply_to_message_id: int | None = None
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "message_id": self.message_id,
            "chat_id": self.chat_id,
            "text": self.text,
            "direction": self.direction,
            "timestamp": self.timestamp.isoformat(),
            "reply_to_message_id": self.reply_to_message_id,
        }


class MessageStore:
    """
    In-memory store for message history.
    
    Maintains a bounded history of messages per chat, providing retrieval
    for the get_messages tool.
    
    Attributes:
        _messages: Dict mapping chat_id to list of StoredMessage
        _max_per_chat: Maximum messages to retain per chat
    
    Example:
        store = MessageStore(max_per_chat=100)
        store.add_outgoing(chat_id=123, message_id=456, text="Hello!")
        store.add_incoming(chat_id=123, message_id=457, text="Hi there!")
        messages = store.get_messages(chat_id=123, limit=10)
    """
    
    def __init__(self, max_per_chat: int = 100):
        """
        Initialize the MessageStore.
        
        Args:
            max_per_chat: Maximum number of messages to retain per chat.
                         Oldest messages are dropped when limit is exceeded.
        """
        self._messages: dict[int, list[StoredMessage]] = {}
        self._max_per_chat = max_per_chat
    
    def add_outgoing(
        self, 
        chat_id: int, 
        message_id: int, 
        text: str,
        reply_to_message_id: int | None = None,
    ) -> StoredMessage:
        """
        Store an outgoing (bot-sent) message.
        
        Args:
            chat_id: Telegram chat ID
            message_id: Telegram message ID
            text: Message text
            reply_to_message_id: ID of message being replied to
            
        Returns:
            The stored message object
        """
        return self._add_message(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            direction="outgoing",
            reply_to_message_id=reply_to_message_id,
        )
    
    def add_incoming(
        self, 
        chat_id: int, 
        message_id: int, 
        text: str,
        reply_to_message_id: int | None = None,
    ) -> StoredMessage:
        """
        Store an incoming (user-sent) message.
        
        Args:
            chat_id: Telegram chat ID
            message_id: Telegram message ID
            text: Message text
            reply_to_message_id: ID of message being replied to
            
        Returns:
            The stored message object
        """
        return self._add_message(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            direction="incoming",
            reply_to_message_id=reply_to_message_id,
        )
    
    def _add_message(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        direction: Literal["incoming", "outgoing"],
        reply_to_message_id: int | None = None,
    ) -> StoredMessage:
        """Internal method to add a message to storage."""
        if chat_id not in self._messages:
            self._messages[chat_id] = []
        
        message = StoredMessage(
            message_id=message_id,
            chat_id=chat_id,
            text=text,
            direction=direction,
            reply_to_message_id=reply_to_message_id,
        )
        
        self._messages[chat_id].append(message)
        
        if len(self._messages[chat_id]) > self._max_per_chat:
            self._messages[chat_id] = self._messages[chat_id][-self._max_per_chat:]
        
        return message
    
    def get_messages(
        self, 
        chat_id: int, 
        limit: int = 10,
        before_message_id: int | None = None,
    ) -> list[StoredMessage]:
        """
        Retrieve recent messages from a chat.
        
        Args:
            chat_id: Telegram chat ID
            limit: Maximum number of messages to return
            before_message_id: Only return messages before this ID (for pagination)
            
        Returns:
            List of StoredMessage, most recent last
        """
        if chat_id not in self._messages:
            return []
        
        messages = self._messages[chat_id]
        
        if before_message_id is not None:
            messages = [m for m in messages if m.message_id < before_message_id]
        
        return messages[-limit:]
    
    def get_last_message(self, chat_id: int) -> StoredMessage | None:
        """Get the most recent message in a chat."""
        if chat_id not in self._messages or not self._messages[chat_id]:
            return None
        return self._messages[chat_id][-1]
    
    def clear_chat(self, chat_id: int) -> None:
        """Clear all messages for a chat."""
        if chat_id in self._messages:
            del self._messages[chat_id]
    
    def get_chat_ids(self) -> list[int]:
        """Get all chat IDs with stored messages."""
        return list(self._messages.keys())
