/**
 * Express App - HTTP API endpoints for Telegram MCP Server
 */

import express, { Request, Response, NextFunction } from 'express';
import { getManager, initManager, shutdownManager } from './client-manager.js';
import { ResponseManager } from './response-manager.js';
import { formatMessage, mapChoiceIndex } from './utils/markdown.js';
import { registry, trackRequest } from './metrics.js';
import {
    InteractRequest,
    HealthResponse,
    POLL_TIMEOUT,
    InlineKeyboardMarkup,
} from './utils/types.js';
import * as metrics from './metrics.js';
import * as fs from 'fs';
import * as path from 'path';
import { containsMarkdownTable, extractTableFromText, renderTableAsImage, isSmallTable, convertTableToUnicode, extractAllTables, TableSegment } from './utils/table-renderer.js';

const app = express();
app.use(express.json({ limit: '50mb' }));
app.use(express.urlencoded({ limit: '50mb', extended: true }));

// ============================================================================
// Middleware
// ============================================================================

// Request timing middleware
app.use((req: Request, res: Response, next: NextFunction) => {
    const start = Date.now();

    res.on('finish', () => {
        const duration = (Date.now() - start) / 1000;
        trackRequest(req.path, req.method, res.statusCode, duration);
    });

    next();
});

// ============================================================================
// Utility Functions
// ============================================================================

function isInternalRequest(req: Request): boolean {
    // If X-Forwarded-For exists, request came through reverse proxy from outside
    const forwardedFor = req.headers['x-forwarded-for'];
    const realIp = req.headers['x-real-ip'];

    if (forwardedFor || realIp) {
        return false;
    }

    // Check localhost
    const ip = req.ip || req.socket.remoteAddress || '';
    return ip === '127.0.0.1' || ip === '::1' || ip.includes('172.') || ip.includes('192.168.');
}

function embedAgentInButtons(buttons: { text: string; callback_data: string }[][], agentId: string): InlineKeyboardMarkup {
    return {
        inline_keyboard: buttons.map(row =>
            row.map(btn => ({
                text: btn.text,
                callback_data: `${agentId}:${btn.callback_data}`,
            }))
        ),
    };
}

// ============================================================================
// Health & Monitoring Endpoints
// ============================================================================

app.get('/health', async (req: Request, res: Response) => {
    const manager = getManager();
    let pendingRequests = 0;

    // This is a simplified version - in production, iterate over clients
    const response: HealthResponse = {
        status: 'healthy',
        service: 'telegram-mcp-server',
        pending_requests: pendingRequests,
    };

    res.json(response);
});

app.get('/stats', async (req: Request, res: Response) => {
    if (!isInternalRequest(req)) {
        res.status(403).json({ error: 'Forbidden - internal only' });
        return;
    }

    // Get stats from persistent analytics
    const { getAnalytics } = await import('./analytics.js');
    const stats = getAnalytics().getStats();

    // Update Prometheus gauges
    metrics.updateUserStats(
        stats.unique_users,
        stats.total_requests,
        stats.total_messages_sent,
        stats.total_messages_received,
        stats.active_users_24h
    );

    res.json(stats);
});

app.get('/metrics', async (req: Request, res: Response) => {
    if (!isInternalRequest(req)) {
        res.status(403).json({ error: 'Forbidden - internal only' });
        return;
    }

    // Update Prometheus gauges from persistent analytics
    const { getAnalytics } = await import('./analytics.js');
    const stats = getAnalytics().getStats();
    metrics.updateUserStats(
        stats.unique_users,
        stats.total_requests,
        stats.total_messages_sent,
        stats.total_messages_received,
        stats.active_users_24h
    );

    res.set('Content-Type', registry.contentType);
    res.send(await registry.metrics());
});

app.get('/debug/cleanup', async (req: Request, res: Response) => {
    const manager = getManager();
    // TODO: Implement cleanup across all clients
    res.json({
        cleaned: 0,
        sessions_cleaned: 0,
        status: 'ok',
    });
});

// ============================================================================
// API Endpoints
// ============================================================================

app.post('/api/interact', async (req: Request, res: Response) => {
    try {
        // Get headers
        const chatIdStr = req.headers['x-chat-id'] as string;
        if (!chatIdStr) {
            res.status(400).json({ error: 'X-Chat-Id header required' });
            return;
        }

        const chatId = parseInt(chatIdStr, 10);
        if (isNaN(chatId)) {
            res.status(400).json({ error: 'Invalid X-Chat-Id' });
            return;
        }

        const agentName = req.headers['x-agent-name'] as string || 'default';
        const sessionName = req.headers['x-session-name'] as string || '';

        const body: InteractRequest = req.body;
        const {
            message,
            wait_for_reply = false,
            choices,
            media_url,
            media_data,
            media_filename,
        } = body;
        let { media_type } = body;

        // Validate
        if (!message && !media_url && !media_data) {
            res.status(400).json({ error: 'message, media_url, or media_data required' });
            return;
        }

        // Get client
        const token = process.env.TELEGRAM_BOT_TOKEN;
        if (!token) {
            res.status(500).json({ error: 'Server not configured' });
            return;
        }

        const manager = getManager();
        const managed = await manager.getOrCreateClient(token);
        const { client, responseManager } = managed;

        // Handle base64 encoded media
        let mediaSource: string | { source: Buffer; filename?: string } | undefined;
        let tempFilePath: string | undefined;

        if (media_data) {
            // Decode base64 to buffer
            const fileBuffer = Buffer.from(media_data, 'base64');

            // Get extension from filename
            const ext = media_filename ? path.extname(media_filename).toLowerCase() : '';

            // Infer media_type from extension if not provided
            if (!media_type && ext) {
                const typeMap: Record<string, 'photo' | 'video' | 'audio' | 'document'> = {
                    '.jpg': 'photo', '.jpeg': 'photo', '.png': 'photo', '.gif': 'photo', '.webp': 'photo',
                    '.mp4': 'video', '.mov': 'video', '.avi': 'video', '.webm': 'video',
                    '.mp3': 'audio', '.ogg': 'audio', '.wav': 'audio', '.m4a': 'audio',
                };
                media_type = typeMap[ext] || 'document';
            }

            // Use buffer directly with Telegraf
            mediaSource = { source: fileBuffer, filename: media_filename };
        } else if (media_url) {
            mediaSource = media_url;
        }

        // Handle media if present
        if (mediaSource) {
            let messageId: number;
            let requestId: string | undefined;

            // Build reply markup
            let replyMarkup: InlineKeyboardMarkup | undefined;
            if (choices && choices.length > 0) {
                const buttons = choices.map((choice, i) => [{ text: choice, callback_data: String(i) }]);
                replyMarkup = embedAgentInButtons(buttons, agentName);
            }

            // Format caption if provided (add waiting indicator if needed)
            let caption = message ? formatMessage(message, agentName, wait_for_reply).text : undefined;
            if (wait_for_reply && !caption) {
                caption = '⏳ Waiting for your reply\\.\\.\\.';
            }

            // Create pending request if waiting
            if (wait_for_reply) {
                const result = await responseManager.createPending(
                    chatId,
                    agentName,
                    agentName !== 'default' ? agentName : undefined,
                    sessionName || undefined
                );
                requestId = result.requestId;
                if (choices && choices.length > 0) {
                    responseManager.storeChoices(requestId, choices);
                }
            }

            switch (media_type) {
                case 'photo':
                    messageId = await client.sendPhoto(chatId, mediaSource, caption, replyMarkup);
                    break;
                case 'video':
                    messageId = await client.sendVideo(chatId, mediaSource, caption, replyMarkup);
                    break;
                case 'audio':
                    messageId = await client.sendAudio(chatId, mediaSource, caption, replyMarkup);
                    break;
                case 'document':
                    messageId = await client.sendDocument(chatId, mediaSource, caption, replyMarkup);
                    break;
                default:
                    // Auto-detect from extension - get filename from either string or buffer object
                    const filename = typeof mediaSource === 'string'
                        ? mediaSource
                        : (mediaSource.filename || '');
                    const ext = path.extname(filename).toLowerCase();
                    if (['.jpg', '.jpeg', '.png', '.gif', '.webp'].includes(ext)) {
                        messageId = await client.sendPhoto(chatId, mediaSource, caption, replyMarkup);
                    } else if (['.mp4', '.avi', '.mov', '.webm'].includes(ext)) {
                        messageId = await client.sendVideo(chatId, mediaSource, caption, replyMarkup);
                    } else if (['.mp3', '.wav', '.ogg', '.m4a'].includes(ext)) {
                        messageId = await client.sendAudio(chatId, mediaSource, caption, replyMarkup);
                    } else {
                        messageId = await client.sendDocument(chatId, mediaSource, caption, replyMarkup);
                    }
            }

            // Set message_id for pending request
            if (requestId) {
                responseManager.setMessageId(requestId, messageId);
                responseManager.registerWaitingSession(
                    chatId,
                    agentName !== 'default' ? agentName : 'default',
                    sessionName || 'default',
                    requestId,
                    messageId
                );
            }

            metrics.trackMessageSent(media_type || 'media');

            if (wait_for_reply) {
                res.json({ request_id: requestId, message_id: messageId });
            } else {
                res.json({ reply: null, message_id: messageId });
            }
            return;
        }

        // Text message

        // Check for markdown tables - handle multiple tables
        if (message && containsMarkdownTable(message)) {
            const segments = extractAllTables(message);

            // Check if we have any large tables (need image rendering)
            const hasLargeTables = segments.some(
                s => s.type === 'table' && !isSmallTable(s.content)
            );

            if (!hasLargeTables) {
                // All tables are small - convert to Unicode and send as single text message
                let processedMessage = '';
                for (const segment of segments) {
                    if (segment.type === 'text') {
                        processedMessage += segment.content + '\n\n';
                    } else {
                        // Convert table to Unicode
                        const unicodeTable = convertTableToUnicode(segment.content);
                        if (unicodeTable) {
                            processedMessage += '```\n' + unicodeTable + '\n```\n\n';
                        }
                    }
                }

                // Continue with normal text message flow
                const { text: formattedText, parseMode } = formatMessage(
                    processedMessage.trim(),
                    agentName,
                    wait_for_reply,
                    agentName !== 'default' ? agentName : undefined,
                    sessionName || undefined
                );

                let replyMarkup: InlineKeyboardMarkup | undefined;
                if (choices && choices.length > 0) {
                    const buttons = choices.map((choice, i) => [{ text: choice, callback_data: String(i) }]);
                    replyMarkup = embedAgentInButtons(buttons, agentName);
                    metrics.trackButtonChoices();
                }

                let requestId: string | undefined;
                if (wait_for_reply) {
                    const result = await responseManager.createPending(
                        chatId,
                        agentName,
                        agentName !== 'default' ? agentName : undefined,
                        sessionName || undefined
                    );
                    requestId = result.requestId;
                    if (choices && choices.length > 0) {
                        responseManager.storeChoices(requestId, choices);
                    }
                }

                const messageId = await client.sendMessage(chatId, formattedText, replyMarkup, parseMode);

                if (requestId) {
                    responseManager.setMessageId(requestId, messageId);
                    responseManager.registerWaitingSession(
                        chatId,
                        agentName !== 'default' ? agentName : 'default',
                        sessionName || 'default',
                        requestId,
                        messageId
                    );
                }

                metrics.trackMessageSent('table-unicode');

                if (wait_for_reply) {
                    res.json({ request_id: requestId, message_id: messageId });
                } else {
                    res.json({ reply: null, message_id: messageId });
                }
                return;
            } else {
                // Has large tables - send each segment one by one
                let requestId: string | undefined;
                let lastMessageId: number = 0;

                // Create pending request upfront if waiting
                if (wait_for_reply) {
                    const result = await responseManager.createPending(
                        chatId,
                        agentName,
                        agentName !== 'default' ? agentName : undefined,
                        sessionName || undefined
                    );
                    requestId = result.requestId;
                    if (choices && choices.length > 0) {
                        responseManager.storeChoices(requestId, choices);
                    }
                }

                // Build reply markup (for last message only)
                let replyMarkup: InlineKeyboardMarkup | undefined;
                if (choices && choices.length > 0) {
                    const buttons = choices.map((choice, i) => [{ text: choice, callback_data: String(i) }]);
                    replyMarkup = embedAgentInButtons(buttons, agentName);
                    metrics.trackButtonChoices();
                }

                // Process each segment in order
                for (let i = 0; i < segments.length; i++) {
                    const segment = segments[i];
                    const isLast = i === segments.length - 1;
                    const segmentReplyMarkup = isLast ? replyMarkup : undefined;

                    if (segment.type === 'text') {
                        const { text: formattedText, parseMode } = formatMessage(
                            segment.content,
                            agentName,
                            isLast && wait_for_reply,
                            agentName !== 'default' ? agentName : undefined,
                            sessionName || undefined
                        );
                        lastMessageId = await client.sendMessage(chatId, formattedText, segmentReplyMarkup, parseMode);
                    } else {
                        // Table segment
                        if (isSmallTable(segment.content)) {
                            // Small table - send as Unicode text
                            const unicodeTable = convertTableToUnicode(segment.content);
                            if (unicodeTable) {
                                const { text: formattedText, parseMode } = formatMessage(
                                    '```\n' + unicodeTable + '\n```',
                                    agentName,
                                    isLast && wait_for_reply,
                                    agentName !== 'default' ? agentName : undefined,
                                    sessionName || undefined
                                );
                                lastMessageId = await client.sendMessage(chatId, formattedText, segmentReplyMarkup, parseMode);
                            }
                        } else {
                            // Large table - render as image and send
                            const tableImage = renderTableAsImage(segment.content);
                            if (tableImage) {
                                const mediaSource = { source: tableImage, filename: 'table.png' };
                                const caption = isLast && wait_for_reply
                                    ? '⏳ Waiting for your reply\\.\\.\\.'
                                    : undefined;
                                lastMessageId = await client.sendPhoto(chatId, mediaSource, caption, segmentReplyMarkup);
                            }
                        }
                    }
                }

                if (requestId && lastMessageId) {
                    responseManager.setMessageId(requestId, lastMessageId);
                    responseManager.registerWaitingSession(
                        chatId,
                        agentName !== 'default' ? agentName : 'default',
                        sessionName || 'default',
                        requestId,
                        lastMessageId
                    );
                }

                metrics.trackMessageSent('table-multi');

                if (wait_for_reply) {
                    res.json({ request_id: requestId, message_id: lastMessageId });
                } else {
                    res.json({ reply: null, message_id: lastMessageId });
                }
                return;
            }
        }

        const { text: formattedText, parseMode } = formatMessage(
            message!,
            agentName,
            wait_for_reply,
            agentName !== 'default' ? agentName : undefined,
            sessionName || undefined
        );

        // Build reply markup
        let replyMarkup: InlineKeyboardMarkup | undefined;
        if (choices && choices.length > 0) {
            const buttons = choices.map((choice, i) => [{ text: choice, callback_data: String(i) }]);
            replyMarkup = embedAgentInButtons(buttons, agentName);
            metrics.trackButtonChoices();
        }

        // Register pending request if waiting
        let requestId: string | undefined;
        if (wait_for_reply) {
            const result = await responseManager.createPending(
                chatId,
                agentName,
                agentName !== 'default' ? agentName : undefined,
                sessionName || undefined
            );
            requestId = result.requestId;
        }

        // Send message
        const messageId = await client.sendMessage(chatId, formattedText, replyMarkup, parseMode);

        if (requestId) {
            responseManager.setMessageId(requestId, messageId);
            responseManager.registerWaitingSession(
                chatId,
                agentName !== 'default' ? agentName : 'default',
                sessionName || 'default',
                requestId,
                messageId
            );
            responseManager.storeChoices(requestId, choices || []);
        }

        metrics.trackMessageSent('text');

        if (wait_for_reply) {
            res.json({ request_id: requestId, message_id: messageId });
        } else {
            res.json({ reply: null, message_id: messageId });
        }
    } catch (error) {
        console.error('Error in /api/interact:', error);
        res.status(500).json({ error: String(error) });
    }
});

app.get('/api/poll', async (req: Request, res: Response) => {
    try {
        const chatIdStr = req.headers['x-chat-id'] as string;
        if (!chatIdStr) {
            res.status(400).json({ error: 'X-Chat-Id header required' });
            return;
        }

        const chatId = parseInt(chatIdStr, 10);
        if (isNaN(chatId)) {
            res.status(400).json({ error: 'Invalid X-Chat-Id' });
            return;
        }

        const requestId = req.query.request_id as string;
        if (!requestId) {
            res.status(400).json({ error: 'request_id required' });
            return;
        }

        const token = process.env.TELEGRAM_BOT_TOKEN;
        if (!token) {
            res.status(500).json({ error: 'Server not configured' });
            return;
        }

        const manager = getManager();
        const managed = await manager.getOrCreateClient(token);
        const { responseManager } = managed;

        const pending = responseManager.getPending(requestId);
        if (!pending) {
            // Check if reply was already resolved
            const resolvedReply = responseManager.getResolvedReply(requestId);
            if (resolvedReply !== undefined) {
                responseManager.clearResolvedReply(requestId);
                res.json({ status: 'completed', reply: resolvedReply });
                return;
            }
            res.status(404).json({ error: 'Request not found or expired' });
            return;
        }

        if (pending.chat_id !== chatId) {
            res.status(404).json({ error: 'Request not found' });
            return;
        }

        // Refresh TTL on each poll (sliding window timeout)
        responseManager.refreshPending(requestId);

        // Refresh waiting session
        if (pending.project_name && pending.session_name) {
            responseManager.refreshWaitingSession(chatId, pending.project_name, pending.session_name);
        }

        // Wait for response with 30 second timeout
        const result = await responseManager.waitForResponse(requestId, POLL_TIMEOUT);
        res.json(result);

    } catch (error) {
        console.error('Error in /api/poll:', error);
        res.status(500).json({ error: String(error) });
    }
});

app.get('/api/messages', async (req: Request, res: Response) => {
    try {
        const chatIdStr = req.headers['x-chat-id'] as string;
        if (!chatIdStr) {
            res.status(400).json({ error: 'X-Chat-Id header required' });
            return;
        }

        const chatId = parseInt(chatIdStr, 10);
        if (isNaN(chatId)) {
            res.status(400).json({ error: 'Invalid X-Chat-Id' });
            return;
        }

        const limit = Math.min(50, Math.max(1, parseInt(req.query.limit as string) || 10));

        const token = process.env.TELEGRAM_BOT_TOKEN;
        if (!token) {
            res.status(500).json({ error: 'Server not configured' });
            return;
        }

        const manager = getManager();
        const managed = await manager.getOrCreateClient(token);
        const messages = managed.messageStore.getMessages(chatId, limit);

        res.json({
            messages,
            count: messages.length,
        });
    } catch (error) {
        console.error('Error in /api/messages:', error);
        res.status(500).json({ error: String(error) });
    }
});

// ============================================================================
// Landing Page
// ============================================================================

app.get('/', (req: Request, res: Response) => {
    const landingPath = path.join(process.cwd(), 'landing', 'index.html');
    if (fs.existsSync(landingPath)) {
        res.sendFile(landingPath);
    } else {
        res.send(`
      <html>
        <body>
          <h1>Telegram MCP Server</h1>
          <p>Server is running.</p>
        </body>
      </html>
    `);
    }
});

// ============================================================================
// Server Startup
// ============================================================================

export async function startServer(port: number = 8000): Promise<void> {
    // Initialize client manager
    await initManager();

    // Start HTTP server
    app.listen(port, () => {
        console.info(`Telegram MCP Server listening on port ${port}`);
    });

    // Handle shutdown
    process.on('SIGTERM', async () => {
        console.info('Received SIGTERM, shutting down...');
        await shutdownManager();
        process.exit(0);
    });

    process.on('SIGINT', async () => {
        console.info('Received SIGINT, shutting down...');
        await shutdownManager();
        process.exit(0);
    });
}

export { app };
