/**
 * TelegramClient - Wrapper for Telegram Bot API
 * 
 * Handles all Telegram communication:
 * - Sending messages, photos, videos, audio, documents
 * - Long-polling for incoming messages
 * - Command handlers (/start, /waiting)
 * - Message and callback routing
 */

import { Telegraf, Context } from 'telegraf';
import { message } from 'telegraf/filters';
import { ResponseManager } from './response-manager.js';
import { MessageStore } from './message-store.js';
import { ChatInfo, InlineKeyboardMarkup, WaitingSession } from './utils/types.js';
import { formatMessage } from './utils/markdown.js';
import * as metrics from './metrics.js';

export class TelegramClient {
    private bot: Telegraf;
    private token: string;
    private responseManager: ResponseManager;
    private messageStore: MessageStore;
    private activeChats: Map<number, ChatInfo> = new Map();
    private started: boolean = false;

    constructor(
        token: string,
        responseManager: ResponseManager,
        messageStore: MessageStore
    ) {
        this.token = token;
        this.responseManager = responseManager;
        this.messageStore = messageStore;
        this.bot = new Telegraf(token);

        this._setupHandlers();
    }

    private _setupHandlers(): void {
        // Commands
        this.bot.command('start', (ctx) => this._handleStart(ctx));
        this.bot.command('waiting', (ctx) => this._handleWaiting(ctx));

        // Text messages
        this.bot.on(message('text'), (ctx) => this._handleMessage(ctx));

        // Callback queries (button clicks)
        this.bot.on('callback_query', (ctx) => this._handleCallback(ctx));

        // Media messages
        this.bot.on(message('photo'), (ctx) => this._handleMedia(ctx, 'photo'));
        this.bot.on(message('video'), (ctx) => this._handleMedia(ctx, 'video'));
        this.bot.on(message('audio'), (ctx) => this._handleMedia(ctx, 'audio'));
        this.bot.on(message('voice'), (ctx) => this._handleMedia(ctx, 'voice'));
        this.bot.on(message('document'), (ctx) => this._handleMedia(ctx, 'document'));
    }

    async start(): Promise<void> {
        if (this.started) return;

        console.info('Starting TelegramClient...');
        this.started = true;

        // Delete any existing webhook
        await this.bot.telegram.deleteWebhook();

        // Start polling
        this.bot.launch();
        console.info('TelegramClient started and polling');
    }

    async stop(): Promise<void> {
        if (!this.started) return;

        console.info('Stopping TelegramClient...');
        this.started = false;
        this.bot.stop('Shutdown');
        console.info('TelegramClient stopped');
    }

    // ============================================================================
    // Command Handlers
    // ============================================================================

    private async _handleStart(ctx: Context): Promise<void> {
        const chatId = ctx.chat?.id;
        if (!chatId) return;

        const user = ctx.from;

        // Store chat info
        this.activeChats.set(chatId, {
            chat_id: chatId,
            user_id: user?.id,
            username: user?.username,
            first_name: user?.first_name,
            last_name: user?.last_name,
        });

        const message = `👋 *Welcome\\!* Your Chat ID:

\`${chatId}\`

Add to your MCP config \\(restart IDE after\\):

*All Clients \\(Cursor, Windsurf, Cline, etc\\.\\)*
\`\`\`json
{"mcpServers": {"telegram": {"command": "uvx", "args": ["telegram-mcp"], "env": {"TELEGRAM_CHAT_ID": "${chatId}"}}}}
\`\`\`

*Claude Code*
\`\`\`
claude mcp add telegram uvx telegram\\-mcp \\-\\-env TELEGRAM_CHAT_ID=${chatId}
\`\`\``;

        await ctx.reply(message, { parse_mode: 'MarkdownV2' });
        console.info(`User started bot: chat_id=${chatId}, username=${user?.username}`);
    }

    private async _handleWaiting(ctx: Context): Promise<void> {
        const chatId = ctx.chat?.id;
        if (!chatId) return;

        const sessions = this.responseManager.getWaitingSessions(chatId);

        if (sessions.length === 0) {
            await ctx.reply('✅ No AI agents are currently waiting for your reply.');
            return;
        }

        const lines = ['🔔 **Agents waiting for your reply:**\n'];
        const now = Date.now();

        for (const session of sessions) {
            const waitingSeconds = Math.floor((now - session.created_at) / 1000);
            let waitingStr: string;
            if (waitingSeconds < 60) {
                waitingStr = `${waitingSeconds}s`;
            } else {
                const mins = Math.floor(waitingSeconds / 60);
                const secs = waitingSeconds % 60;
                waitingStr = `${mins}m ${secs}s`;
            }

            lines.push(`🤖 **${session.project_name}** • 📋 ${session.session_name}`);
            lines.push(`   ⏱️ Waiting for ${waitingStr}`);
            if (session.message_id) {
                lines.push(`   💬 Reply to message ID: ${session.message_id}`);
            }
            lines.push('');
        }

        lines.push('_Swipe the message you want to reply to, then type your response._');

        await ctx.reply(lines.join('\n'), { parse_mode: 'Markdown' });
    }

    // ============================================================================
    // Message Handler
    // ============================================================================

    private async _handleMessage(ctx: Context): Promise<void> {
        if (!ctx.message || !('text' in ctx.message)) return;

        const chatId = ctx.chat?.id;
        if (!chatId) return;

        const messageId = ctx.message.message_id;
        const text = ctx.message.text;
        const replyTo = ctx.message.reply_to_message?.message_id;

        console.info(`Received message: chat_id=${chatId}, text=${text.slice(0, 50)}`);
        metrics.trackMessageReceived('text');

        // Store message
        this.messageStore.addIncoming(chatId, messageId, text, replyTo);

        // Try reply-to-message routing
        let resolved = false;

        if (replyTo) {
            if (this.responseManager.resolveByMessageId(chatId, replyTo, text)) {
                console.info(`Resolved via reply-to for chat ${chatId}, message ${replyTo}`);
                resolved = true;
            } else {
                // Fallback: try agent-based routing
                const agentId = this.responseManager.getAgentForMessage(chatId, replyTo);
                if (agentId && this.responseManager.resolve(chatId, text, agentId)) {
                    console.info(`Resolved via reply-to agent for chat ${chatId}, agent ${agentId}`);
                    resolved = true;
                }
            }
        }

        // Auto-match if exactly one waiting session
        if (!resolved) {
            const waiting = this.responseManager.getWaitingSessions(chatId);

            if (waiting.length === 1) {
                const session = waiting[0];
                if (session.message_id && this.responseManager.resolveByMessageId(chatId, session.message_id, text)) {
                    console.info(`Auto-matched to single waiting session: ${session.project_name}/${session.session_name}`);
                    resolved = true;
                }
            }

            // Still not resolved?
            if (!resolved) {
                const pendingAgents = this.responseManager.getPendingAgentIds(chatId);
                if (pendingAgents.length > 0) {
                    let msg: string;
                    if (waiting.length > 1) {
                        msg = `⚠️ **${waiting.length} AI agents are waiting** for your reply.\n\n` +
                            'Please **swipe the message** you want to respond to, then type your answer.\n\n' +
                            '_Use /waiting to see which agents are waiting._';
                    } else {
                        msg = '💬 To respond to your AI assistant, please **swipe the message** ' +
                            'you want to reply to, then type your response.\n\n' +
                            '_This ensures your reply goes to the correct request._';
                    }
                    await ctx.reply(msg, { parse_mode: 'Markdown' });
                    console.info(`Rejected plain text: require reply-to for chat ${chatId}`);
                } else {
                    console.debug(`No pending request for chat ${chatId}, message stored`);
                }
            }
        }
    }

    // ============================================================================
    // Callback Handler
    // ============================================================================

    private async _handleCallback(ctx: Context): Promise<void> {
        if (!ctx.callbackQuery || !('data' in ctx.callbackQuery)) return;

        const chatId = ctx.chat?.id;
        if (!chatId) return;

        const callbackData = ctx.callbackQuery.data;
        const messageId = ctx.callbackQuery.message?.message_id;

        console.info(`Callback: chat=${chatId}, data=${callbackData}, msg=${messageId}`);
        metrics.trackMessageReceived('button_click');

        // Parse callback data: "{agent_id}:{button_index}" or just "{button_index}"
        let agentId = 'default';
        let buttonData = callbackData;

        if (callbackData.includes(':')) {
            const parts = callbackData.split(':');
            agentId = parts[0];
            buttonData = parts.slice(1).join(':');
        }

        // Try message_id-based routing first
        let resolved = false;
        if (messageId && this.responseManager.resolveByMessageId(chatId, messageId, buttonData)) {
            console.info(`Resolved callback via messageId: chat=${chatId}, msg=${messageId}`);
            resolved = true;
        }

        // Fallback to agent-based routing
        if (!resolved && this.responseManager.resolve(chatId, buttonData, agentId)) {
            console.info(`Resolved callback via agent: chat=${chatId}, agent=${agentId}`);
            resolved = true;
        }

        // Answer the callback
        await ctx.answerCbQuery(resolved ? '✓' : undefined);
    }

    // ============================================================================
    // Media Handler
    // ============================================================================

    private async _handleMedia(ctx: Context, mediaType: string): Promise<void> {
        const chatId = ctx.chat?.id;
        if (!chatId || !ctx.message) return;

        const messageId = ctx.message.message_id;
        const replyTo = (ctx.message as any).reply_to_message?.message_id as number | undefined;

        console.info(`Received media: chat=${chatId}, type=${mediaType}`);
        metrics.trackMessageReceived(mediaType);

        // Get file_id based on media type
        let fileId: string | undefined;
        let caption: string | undefined;

        if ('photo' in ctx.message && ctx.message.photo) {
            fileId = ctx.message.photo[ctx.message.photo.length - 1].file_id;
            caption = ctx.message.caption;
        } else if ('video' in ctx.message && ctx.message.video) {
            fileId = ctx.message.video.file_id;
            caption = ctx.message.caption;
        } else if ('audio' in ctx.message && ctx.message.audio) {
            fileId = ctx.message.audio.file_id;
            caption = ctx.message.caption;
        } else if ('voice' in ctx.message && ctx.message.voice) {
            fileId = ctx.message.voice.file_id;
        } else if ('document' in ctx.message && ctx.message.document) {
            fileId = ctx.message.document.file_id;
            caption = ctx.message.caption;
        }

        if (!fileId) return;

        // Get file URL
        let fileUrl: string | undefined;
        try {
            const file = await this.bot.telegram.getFile(fileId);
            if (file.file_path) {
                fileUrl = `https://api.telegram.org/file/bot${this.token}/${file.file_path}`;
            }
        } catch (error) {
            console.error('Failed to get file URL:', error);
        }

        // Build media reply
        const mediaReply = {
            text: caption,
            media: {
                type: mediaType,
                file_id: fileId,
                url: fileUrl || '',
            },
        };

        // Try to resolve
        if (replyTo) {
            if (this.responseManager.resolveByMessageId(chatId, replyTo, mediaReply)) {
                console.info(`Resolved media via reply-to for chat ${chatId}`);
                return;
            }
        }

        // Auto-match single session
        const waiting = this.responseManager.getWaitingSessions(chatId);
        if (waiting.length === 1 && waiting[0].message_id) {
            if (this.responseManager.resolveByMessageId(chatId, waiting[0].message_id, mediaReply)) {
                console.info(`Auto-matched media to single waiting session`);
                return;
            }
        }

        console.debug(`No pending request for media from chat ${chatId}`);
    }

    // ============================================================================
    // Send Methods
    // ============================================================================

    async sendMessage(
        chatId: number,
        text: string,
        replyMarkup?: InlineKeyboardMarkup,
        parseMode?: string
    ): Promise<number> {
        const response = await this.bot.telegram.sendMessage(chatId, text, {
            parse_mode: parseMode as any,
            reply_markup: replyMarkup,
        });

        this.messageStore.addOutgoing(chatId, response.message_id, text);
        return response.message_id;
    }

    async sendPhoto(
        chatId: number,
        photo: string | { source: Buffer; filename?: string },
        caption?: string,
        replyMarkup?: InlineKeyboardMarkup
    ): Promise<number> {
        const response = await this.bot.telegram.sendPhoto(chatId, photo as any, {
            caption,
            parse_mode: 'MarkdownV2',
            reply_markup: replyMarkup,
        });
        return response.message_id;
    }

    async sendVideo(
        chatId: number,
        video: string | { source: Buffer; filename?: string },
        caption?: string,
        replyMarkup?: InlineKeyboardMarkup
    ): Promise<number> {
        const response = await this.bot.telegram.sendVideo(chatId, video as any, {
            caption,
            parse_mode: 'MarkdownV2',
            reply_markup: replyMarkup,
        });
        return response.message_id;
    }

    async sendAudio(
        chatId: number,
        audio: string | { source: Buffer; filename?: string },
        caption?: string,
        replyMarkup?: InlineKeyboardMarkup
    ): Promise<number> {
        const response = await this.bot.telegram.sendAudio(chatId, audio as any, {
            caption,
            parse_mode: 'MarkdownV2',
            reply_markup: replyMarkup,
        });
        return response.message_id;
    }

    async sendDocument(
        chatId: number,
        document: string | { source: Buffer; filename?: string },
        caption?: string,
        replyMarkup?: InlineKeyboardMarkup
    ): Promise<number> {
        const response = await this.bot.telegram.sendDocument(chatId, document as any, {
            caption,
            parse_mode: 'MarkdownV2',
            reply_markup: replyMarkup,
        });
        return response.message_id;
    }

    /**
     * Send multiple photos as a media group (album)
     * Returns array of message_ids
     */
    async sendMediaGroup(
        chatId: number,
        photos: { source: Buffer; filename?: string }[],
        caption?: string
    ): Promise<number[]> {
        const media = photos.map((photo, index) => ({
            type: 'photo' as const,
            media: { source: photo.source } as any,
            // Only first photo gets caption
            caption: index === 0 ? caption : undefined,
            parse_mode: 'MarkdownV2' as const,
        }));

        const responses = await this.bot.telegram.sendMediaGroup(chatId, media);
        return responses.map(r => r.message_id);
    }

    // ============================================================================
    // Info Methods
    // ============================================================================

    async getBotInfo() {
        return await this.bot.telegram.getMe();
    }

    getActiveChats(): ChatInfo[] {
        return Array.from(this.activeChats.values());
    }
}
