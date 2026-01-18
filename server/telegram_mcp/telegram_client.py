"""
Telegram Client - Wrapper for Telegram Bot API interactions.

Provides a clean async interface for:
    - Sending messages (fire-and-forget or with tracking)
    - Running the long-polling listener
    - Handling incoming messages and routing them to ResponseManager

Design Notes:
    - Uses python-telegram-bot library (v21+)
    - Long polling runs as background asyncio task
    - All API calls are async
    - No direct dependency on MCP - pure Telegram operations
"""

import asyncio
import logging
from typing import Callable, Awaitable

from telegram import Bot, Update
from telegram.ext import Application, MessageHandler, CommandHandler, CallbackQueryHandler, filters

from telegram_mcp.message_store import MessageStore
from telegram_mcp.response_manager import ResponseManager
from telegram_mcp import metrics

logger = logging.getLogger(__name__)


class TelegramClient:
    """
    Async wrapper for Telegram Bot API.
    
    Handles all Telegram communication including:
    - Sending messages to chats
    - Receiving messages via long polling
    - Routing incoming messages to ResponseManager for blocking calls
    - Storing messages in MessageStore for history
    
    Attributes:
        bot: The underlying telegram.Bot instance
        response_manager: Manager for blocking call correlation
        message_store: Store for message history
        _app: The telegram.ext.Application for updates handling
        _polling_task: Background task running the long-polling loop
    
    Example:
        client = TelegramClient(
            token="BOT_TOKEN",
            response_manager=ResponseManager(),
            message_store=MessageStore(),
        )
        await client.start()
        
        # Send a message
        msg_id = await client.send_message(chat_id=123, text="Hello!")
        
        # Stop when done
        await client.stop()
    """
    
    def __init__(
        self,
        token: str,
        response_manager: ResponseManager,
        message_store: MessageStore,
    ):
        """
        Initialize the Telegram client.
        
        Args:
            token: Telegram Bot API token from @BotFather
            response_manager: Manager for correlating ask_user calls with replies
            message_store: Store for message history
        """
        self._token = token
        self.response_manager = response_manager
        self.message_store = message_store
        
        self.bot = Bot(token=token)
        self._app: Application | None = None
        self._polling_task: asyncio.Task | None = None
        self._started = False
        self._active_chats: dict[int, dict] = {}
    
    async def start(self) -> None:
        """
        Start the Telegram client and begin listening for messages.
        
        This starts the long-polling loop as a background task.
        Must be called before sending messages or receiving updates.
        """
        if self._started:
            logger.warning("TelegramClient already started")
            return
        
        self._app = (
            Application.builder()
            .token(self._token)
            .build()
        )
        
        self._app.add_handler(CommandHandler("start", self._handle_start))
        self._app.add_handler(CommandHandler("waiting", self._handle_waiting))
        self._app.add_handler(MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            self._handle_message,
        ))
        # Handle media messages
        self._app.add_handler(MessageHandler(
            filters.PHOTO | filters.VIDEO | filters.AUDIO | filters.Document.ALL | filters.VOICE,
            self._handle_media,
        ))
        self._app.add_handler(CallbackQueryHandler(self._handle_callback))
        
        await self._app.initialize()
        await self._app.start()
        
        self._polling_task = asyncio.create_task(
            self._run_polling(),
            name="telegram_polling",
        )
        
        self._started = True
        logger.info("TelegramClient started")
    
    async def stop(self) -> None:
        """
        Stop the Telegram client and cleanup resources.
        
        Signals the polling loop to stop, waits for graceful shutdown,
        then shuts down the application.
        """
        if not self._started:
            return
        
        self._started = False
        
        if self._polling_task:
            try:
                await asyncio.wait_for(self._polling_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._polling_task.cancel()
                try:
                    await self._polling_task
                except asyncio.CancelledError:
                    pass
            except asyncio.CancelledError:
                pass
            self._polling_task = None
        
        if self._app:
            await self._app.stop()
            await self._app.shutdown()
            self._app = None
        
        logger.info("TelegramClient stopped")
    
    async def _run_polling(self) -> None:
        """Background task that runs the long-polling loop."""
        if not self._app:
            return
        
        updater = self._app.updater
        if updater:
            try:
                await updater.start_polling(
                    drop_pending_updates=True,
                    allowed_updates=["message", "callback_query"],
                )
                
                while self._started:
                    await asyncio.sleep(0.1)
                
            except Exception as e:
                logger.error(f"Polling error: {e}")
            finally:
                try:
                    await updater.stop()
                except Exception:
                    pass
    
    async def _handle_start(self, update: Update, context) -> None:
        """Handle /start command - sends welcome message with chat ID."""
        if update.effective_chat and update.message:
            chat_id = update.effective_chat.id
            user = update.effective_user
            
            user_info = {
                "chat_id": chat_id,
                "user_id": user.id if user else None,
                "username": user.username if user else None,
                "first_name": user.first_name if user else None,
                "last_name": user.last_name if user else None,
            }
            self._active_chats[chat_id] = user_info
            
            await self.bot.send_message(
                chat_id=chat_id,
                text=(
                    f"👋 *Welcome\\!* Your Chat ID:\n\n"
                    f"`{chat_id}`\n\n"
                    f"Add to your MCP config \\(restart IDE after\\):\n\n"
                    f"*All Clients \\(Cursor, Windsurf, Cline, etc\\.\\)*\n"
                    f"```json\n"
                    f'{{"mcpServers": {{"telegram": {{"command": "uvx", "args": ["telegram-mcp"], "env": {{"TELEGRAM_CHAT_ID": "{chat_id}"}}}}}}}}\n'
                    f"```\n\n"
                    f"*Claude Code*\n"
                    f"```\n"
                    f"claude mcp add telegram uvx telegram\\-mcp \\-\\-env TELEGRAM_CHAT_ID={chat_id}\n"
                    f"```"
                ),
                parse_mode="MarkdownV2",
            )
            logger.info(f"User started bot: chat_id={chat_id}, username={user_info.get('username')}")
    
    async def _handle_waiting(self, update: Update, context) -> None:
        """Handle /waiting command - shows which AI agents are waiting for a reply."""
        import time
        
        if not update.effective_chat or not update.message:
            return
        
        chat_id = update.effective_chat.id
        sessions = self.response_manager.get_waiting_sessions(chat_id)
        
        if not sessions:
            await self.bot.send_message(
                chat_id=chat_id,
                text="✅ No AI agents are currently waiting for your reply."
            )
            return
        
        # Build the message
        lines = ["🔔 **Agents waiting for your reply:**\n"]
        now = time.time()
        
        for session in sessions:
            # Calculate waiting time
            waiting_seconds = int(now - session.created_at)
            if waiting_seconds < 60:
                waiting_str = f"{waiting_seconds}s"
            else:
                mins = waiting_seconds // 60
                secs = waiting_seconds % 60
                waiting_str = f"{mins}m {secs}s"
            
            lines.append(f"🤖 **{session.project_name}** • 📋 {session.session_name}")
            lines.append(f"   ⏱️ Waiting for {waiting_str}")
            if session.message_id:
                lines.append(f"   💬 Reply to message ID: {session.message_id}")
            lines.append("")
        
        lines.append("_Swipe the message you want to reply to, then type your response._")
        
        await self.bot.send_message(
            chat_id=chat_id,
            text="\n".join(lines),
            parse_mode="Markdown"
        )
    
    async def _handle_message(self, update: Update, context) -> None:
        """
        Handle incoming text messages.
        
        Routes messages to ResponseManager if there's a pending ask_user,
        and stores all messages in MessageStore.
        """
        if not update.message or not update.message.text:
            return
        
        chat_id = update.effective_chat.id if update.effective_chat else None
        if chat_id is None:
            return
        
        message_id = update.message.message_id
        text = update.message.text
        reply_to = None
        
        logger.info(f"Received message: chat_id={chat_id}, text={text[:50]}")
        
        # Track metrics
        metrics.track_message_received("text")
        
        if update.message.reply_to_message:
            reply_to = update.message.reply_to_message.message_id
        
        self.message_store.add_incoming(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_to_message_id=reply_to,
        )
        
        # Try reply-to-message routing (REQUIRED for pending requests)
        resolved = False
        if reply_to:
            # Use resolve_by_message_id for precision routing
            if self.response_manager.resolve_by_message_id(chat_id, reply_to, text):
                logger.info(f"Resolved via reply-to for chat {chat_id}, message {reply_to}")
                resolved = True
            else:
                # Fallback: try agent-based routing for the message
                agent_id = self.response_manager.get_agent_for_message(chat_id, reply_to)
                logger.info(f"Reply-to routing fallback: reply_to={reply_to}, agent_id={agent_id}")
                if agent_id and self.response_manager.resolve(chat_id, text, agent_id):
                    logger.info(f"Resolved via reply-to agent for chat {chat_id}, agent {agent_id}")
                    resolved = True
        
        # If not resolved and there are pending requests
        if not resolved:
            # Get waiting sessions for this user
            waiting = self.response_manager.get_waiting_sessions(chat_id)
            
            # If exactly ONE waiting session, auto-match the message to it
            if len(waiting) == 1:
                session = waiting[0]
                if self.response_manager.resolve_by_message_id(chat_id, session.message_id, text):
                    logger.info(f"Auto-matched to single waiting session: {session.project_name}/{session.session_name}")
                    resolved = True
            
            # Still not resolved? Check if there are any pending agents
            if not resolved:
                pending_agents = self.response_manager.get_pending_agent_ids(chat_id)
                if pending_agents:
                    # Multiple sessions waiting or couldn't match - send instructions
                    if len(waiting) > 1:
                        msg = (
                            f"⚠️ **{len(waiting)} AI agents are waiting** for your reply.\n\n"
                            "Please **swipe the message** you want to respond to, then type your answer.\n\n"
                            "_Use /waiting to see which agents are waiting._"
                        )
                    else:
                        msg = (
                            "💬 To respond to your AI assistant, please **swipe the message** "
                            "you want to reply to, then type your response.\n\n"
                            "_This ensures your reply goes to the correct request._"
                        )
                    await self.bot.send_message(
                        chat_id=chat_id,
                        text=msg,
                        parse_mode="Markdown",
                    )
                    logger.info(f"Rejected plain text: require reply-to for chat {chat_id}")
                else:
                    logger.debug(f"No pending request for chat {chat_id}, message stored")
    
    async def _handle_callback(self, update: Update, context) -> None:
        """
        Handle inline keyboard button presses.
        
        Routes button clicks to the correct pending request using:
        1. message_id-based routing (most accurate - the message that has the buttons)
        2. agent_id from callback_data (embedded by sender)
        3. FIFO fallback (legacy)
        """
        query = update.callback_query
        if not query:
            logger.warning("Callback query is None")
            return
        
        logger.info(f"Received callback query: data={query.data}")
        
        # Track metrics
        metrics.track_message_received("button_click")
        
        await query.answer()
        
        if not query.message:
            logger.warning("Could not get message from callback query")
            return
        
        chat_id = query.message.chat_id
        original_message_id = query.message.message_id  # The message that contained the buttons
        
        raw_callback_data = query.data or ""
        logger.info(f"Processing callback: chat_id={chat_id}, message_id={original_message_id}, raw_data={raw_callback_data}")
        
        # Parse callback_data (format: "agent_id:actual_data")
        if ":" in raw_callback_data:
            agent_id, callback_data = raw_callback_data.split(":", 1)
        else:
            agent_id = None
            callback_data = raw_callback_data
        
        self.message_store.add_incoming(
            chat_id=chat_id,
            message_id=original_message_id,
            text=f"[Button: {callback_data}]",
        )
        
        resolved = False
        
        # Priority 1: Use message_id-based routing (most accurate)
        # The button is attached to a specific message, so we route to that message's pending request
        if self.response_manager.resolve_by_message_id(chat_id, original_message_id, callback_data):
            logger.info(f"Resolved callback via message_id: chat={chat_id}, msg={original_message_id}")
            resolved = True
        
        # Priority 2: Use agent_id from callback_data 
        if not resolved and agent_id:
            if self.response_manager.resolve(chat_id, callback_data, agent_id):
                logger.info(f"Resolved callback via agent_id: chat={chat_id}, agent={agent_id}")
                resolved = True
        
        # Priority 3: FIFO fallback (legacy, for messages without proper routing)
        if not resolved:
            pending_agents = self.response_manager.get_pending_agent_ids(chat_id)
            for aid in pending_agents:
                if self.response_manager.resolve(chat_id, callback_data, aid):
                    logger.info(f"Resolved callback via FIFO: chat={chat_id}, agent={aid}")
                    resolved = True
                    break
        
        if not resolved:
            logger.warning(f"No pending request found for callback: chat={chat_id}, msg={original_message_id}")
    
    async def _handle_media(self, update: Update, context) -> None:
        """
        Handle incoming media messages (photos, videos, audio, documents, voice).
        
        Extracts media info and resolves the file_id to a download URL.
        Passes a dict with text and media info to ResponseManager.
        """
        if not update.message:
            return
        
        chat_id = update.effective_chat.id if update.effective_chat else None
        if chat_id is None:
            return
        
        message = update.message
        message_id = message.message_id
        caption = message.caption or ""
        reply_to = message.reply_to_message.message_id if message.reply_to_message else None
        
        # Determine media type and get file_id
        media_type = None
        file_id = None
        
        if message.photo:
            media_type = "photo"
            # Get largest photo size
            file_id = message.photo[-1].file_id
        elif message.video:
            media_type = "video"
            file_id = message.video.file_id
        elif message.audio:
            media_type = "audio"
            file_id = message.audio.file_id
        elif message.voice:
            media_type = "voice"
            file_id = message.voice.file_id
        elif message.document:
            media_type = "document"
            file_id = message.document.file_id
        
        if not file_id:
            logger.warning("Could not extract file_id from media message")
            return
        
        logger.info(f"Received {media_type}: chat_id={chat_id}, file_id={file_id[:20]}...")
        
        # Track metrics
        metrics.track_message_received(media_type)
        
        # Get download URL for the file
        try:
            file = await self.bot.get_file(file_id)
            file_url = file.file_path
        except Exception as e:
            logger.error(f"Failed to get file URL: {e}")
            file_url = None
        
        # Create structured reply with media info
        reply_data = {
            "text": caption,
            "media": {
                "type": media_type,
                "file_id": file_id,
                "url": file_url,
            }
        }
        
        # Store in message store
        self.message_store.add_incoming(
            chat_id=chat_id,
            message_id=message_id,
            text=f"[{media_type.title()}: {caption or 'no caption'}]",
            reply_to_message_id=reply_to,
        )
        
        # Try to resolve to a pending request
        resolved = False
        
        # Try reply-to-message routing first (most accurate)
        if reply_to:
            if self.response_manager.resolve_by_message_id(chat_id, reply_to, reply_data):
                logger.info(f"Resolved media via reply-to for chat {chat_id}, message {reply_to}")
                resolved = True
            else:
                # Fallback: agent-based routing
                agent_id = self.response_manager.get_agent_for_message(chat_id, reply_to)
                if agent_id and self.response_manager.resolve(chat_id, reply_data, agent_id):
                    logger.info(f"Resolved media via reply-to agent for chat {chat_id}, agent {agent_id}")
                    resolved = True
        
        # If not resolved and there are pending requests, require reply-to
        if not resolved:
            pending_agents = self.response_manager.get_pending_agent_ids(chat_id)
            if pending_agents:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=(
                        "💬 To respond to your AI assistant, please **swipe the message** "
                        "you want to reply to, then send your media.\n\n"
                        "_This ensures your reply goes to the correct request._"
                    ),
                    parse_mode="Markdown",
                )
                logger.info(f"Rejected plain media: require reply-to for chat {chat_id}")
            else:
                logger.debug(f"No pending request for media from chat {chat_id}")
    
    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_to_message_id: int | None = None,
        parse_mode: str | None = None,
        reply_markup: dict | None = None,
    ) -> int:
        """
        Send a message to a Telegram chat.
        
        Args:
            chat_id: Telegram chat ID to send to
            text: Message text (supports Markdown formatting)
            reply_to_message_id: Optional message ID to reply to
            parse_mode: Message parse mode ("Markdown", "MarkdownV2", "HTML", or None)
            reply_markup: Optional inline keyboard markup dict
            
        Returns:
            The message ID of the sent message
            
        Raises:
            telegram.error.TelegramError: If sending fails
        """
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        
        keyboard = None
        if reply_markup and "inline_keyboard" in reply_markup:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(btn.get("text", ""), callback_data=btn.get("callback_data", ""))
                 for btn in row]
                for row in reply_markup["inline_keyboard"]
            ])
        
        message = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_to_message_id=reply_to_message_id,
            parse_mode=parse_mode,
            reply_markup=keyboard,
        )
        
        self.message_store.add_outgoing(
            chat_id=chat_id,
            message_id=message.message_id,
            text=text,
            reply_to_message_id=reply_to_message_id,
        )
        
        logger.debug(f"Sent message {message.message_id} to chat {chat_id}")
        return message.message_id
    
    async def get_bot_info(self) -> dict:
        """Get information about the bot."""
        me = await self.bot.get_me()
        return {
            "id": me.id,
            "username": me.username,
            "first_name": me.first_name,
        }
    
    def get_active_chats(self) -> list[dict]:
        """
        Get list of active chats that have interacted with the bot.
        
        Returns:
            List of chat info dicts containing chat_id, username, first_name, etc.
        """
        return list(self._active_chats.values())
    
    async def send_photo(
        self,
        chat_id: int,
        photo: str,
        caption: str | None = None,
        reply_markup: dict | None = None,
    ) -> int:
        """
        Send a photo to a Telegram chat.
        
        Args:
            chat_id: Telegram chat ID
            photo: URL or file_id of the photo
            caption: Optional caption text
            reply_markup: Optional inline keyboard markup
            
        Returns:
            The message ID of the sent message
        """
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        
        keyboard = None
        if reply_markup and "inline_keyboard" in reply_markup:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(btn.get("text", ""), callback_data=btn.get("callback_data", ""))
                 for btn in row]
                for row in reply_markup["inline_keyboard"]
            ])
        
        message = await self.bot.send_photo(
            chat_id=chat_id,
            photo=photo,
            caption=caption,
            reply_markup=keyboard,
        )
        
        logger.debug(f"Sent photo {message.message_id} to chat {chat_id}")
        return message.message_id
    
    async def send_video(
        self,
        chat_id: int,
        video: str,
        caption: str | None = None,
        reply_markup: dict | None = None,
    ) -> int:
        """
        Send a video to a Telegram chat.
        
        Args:
            chat_id: Telegram chat ID
            video: URL or file_id of the video
            caption: Optional caption text
            reply_markup: Optional inline keyboard markup
            
        Returns:
            The message ID of the sent message
        """
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        
        keyboard = None
        if reply_markup and "inline_keyboard" in reply_markup:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(btn.get("text", ""), callback_data=btn.get("callback_data", ""))
                 for btn in row]
                for row in reply_markup["inline_keyboard"]
            ])
        
        message = await self.bot.send_video(
            chat_id=chat_id,
            video=video,
            caption=caption,
            reply_markup=keyboard,
        )
        
        logger.debug(f"Sent video {message.message_id} to chat {chat_id}")
        return message.message_id
    
    async def send_audio(
        self,
        chat_id: int,
        audio: str,
        caption: str | None = None,
        reply_markup: dict | None = None,
    ) -> int:
        """
        Send an audio file to a Telegram chat.
        
        Args:
            chat_id: Telegram chat ID
            audio: URL or file_id of the audio
            caption: Optional caption text
            reply_markup: Optional inline keyboard markup
            
        Returns:
            The message ID of the sent message
        """
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        
        keyboard = None
        if reply_markup and "inline_keyboard" in reply_markup:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(btn.get("text", ""), callback_data=btn.get("callback_data", ""))
                 for btn in row]
                for row in reply_markup["inline_keyboard"]
            ])
        
        message = await self.bot.send_audio(
            chat_id=chat_id,
            audio=audio,
            caption=caption,
            reply_markup=keyboard,
        )
        
        logger.debug(f"Sent audio {message.message_id} to chat {chat_id}")
        return message.message_id
    
    async def send_document(
        self,
        chat_id: int,
        document: str,
        caption: str | None = None,
        reply_markup: dict | None = None,
    ) -> int:
        """
        Send a document to a Telegram chat.
        
        Args:
            chat_id: Telegram chat ID
            document: URL or file_id of the document
            caption: Optional caption text
            reply_markup: Optional inline keyboard markup
            
        Returns:
            The message ID of the sent message
        """
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        
        keyboard = None
        if reply_markup and "inline_keyboard" in reply_markup:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(btn.get("text", ""), callback_data=btn.get("callback_data", ""))
                 for btn in row]
                for row in reply_markup["inline_keyboard"]
            ])
        
        message = await self.bot.send_document(
            chat_id=chat_id,
            document=document,
            caption=caption,
            reply_markup=keyboard,
        )
        
        logger.debug(f"Sent document {message.message_id} to chat {chat_id}")
        return message.message_id
    
    async def get_file_url(self, file_id: str) -> str:
        """
        Get the download URL for a file.
        
        Args:
            file_id: Telegram file_id
            
        Returns:
            URL to download the file
        """
        file = await self.bot.get_file(file_id)
        return file.file_path

