/**
 * ResponseManager - Handles correlation between outgoing questions and Telegram replies
 * 
 * TypeScript port of Python's ResponseManager with the same functionality:
 * - Create pending requests with async promises
 * - Resolve by message_id or agent_id
 * - Track waiting sessions for /waiting command
 * - Cleanup expired requests automatically
 */

import { v4 as uuidv4 } from 'uuid';
import {
    PendingRequest,
    WaitingSession,
    MediaReply,
    DEFAULT_REQUEST_TTL,
    DEFAULT_TIMEOUT,
    WAITING_SESSION_EXPIRY,
    MAX_PENDING_PER_KEY,
} from './utils/types.js';

export class ResponseManager {
    // Main storage
    private _pending: Map<string, PendingRequest> = new Map();
    private _chatAgentPending: Map<string, string[]> = new Map(); // "chatId:agentId" -> request_ids
    private _messageToRequest: Map<string, string> = new Map(); // "chatId:messageId" -> request_id
    private _choices: Map<string, string[]> = new Map(); // request_id -> choices
    private _waitingSessions: Map<string, WaitingSession> = new Map(); // "chatId:project:session" -> session
    private _resolvedReplies: Map<string, string | MediaReply> = new Map(); // request_id -> reply (stored temporarily)
    private _promises: Map<string, Promise<string | MediaReply>> = new Map(); // request_id -> promise

    private defaultTimeout: number;
    private requestTtl: number;

    constructor(
        defaultTimeout: number = DEFAULT_TIMEOUT,
        requestTtl: number = DEFAULT_REQUEST_TTL
    ) {
        this.defaultTimeout = defaultTimeout;
        // Allow override via environment variable (in seconds)
        this.requestTtl = process.env.REQUEST_TTL 
            ? parseInt(process.env.REQUEST_TTL, 10) 
            : requestTtl;
        console.info(`ResponseManager initialized with TTL: ${this.requestTtl}s (${this.requestTtl / 3600}h)`);
    }

    // ============================================================================
    // Choice Management
    // ============================================================================

    storeChoices(requestId: string, choices: string[]): void {
        if (choices && choices.length > 0) {
            this._choices.set(requestId, choices);
        }
    }

    getChoices(requestId: string): string[] | undefined {
        return this._choices.get(requestId);
    }

    // ============================================================================
    // Pending Request Management
    // ============================================================================

    getPending(requestId: string): PendingRequest | undefined {
        const pending = this._pending.get(requestId);
        if (!pending) return undefined;

        // Check if expired (based on last_poll, not created_at)
        if (this.isExpired(requestId)) {
            console.warn(`get_pending: request ${requestId} expired (no poll for ${this.requestTtl}s), cleaning up`);
            pending.reject(new Error(`Request expired - no polling activity for ${this.requestTtl}s`));
            this.cleanup(requestId);
            return undefined;
        }

        return pending;
    }

    /**
     * Refresh the TTL for a pending request (called on each poll)
     */
    refreshPending(requestId: string): boolean {
        const pending = this._pending.get(requestId);
        if (!pending) return false;

        pending.last_poll = Date.now();
        console.debug(`Refreshed TTL for request ${requestId.slice(0, 8)}...`);
        return true;
    }

    private _keyFor(chatId: number, agentId: string): string {
        return `${chatId}:${agentId}`;
    }

    private _cleanupStaleForKey(key: string): number {
        const requestIds = this._chatAgentPending.get(key);
        if (!requestIds) return 0;

        let cleaned = 0;
        const validIds: string[] = [];

        for (const requestId of requestIds) {
            const pending = this._pending.get(requestId);

            // Orphaned
            if (!pending) {
                console.warn(`Recovery: orphaned request_id ${requestId} for key ${key}`);
                cleaned++;
                continue;
            }

            // Expired (check last_poll, not created_at)
            if (Date.now() - pending.last_poll > this.requestTtl * 1000) {
                console.warn(`Recovery: expired request_id ${requestId} for key ${key} (no poll activity)`);
                pending.reject(new Error(`Request expired - no polling activity for ${this.requestTtl}s`));
                this._pending.delete(requestId);
                cleaned++;
                continue;
            }

            validIds.push(requestId);
        }

        if (validIds.length > 0) {
            this._chatAgentPending.set(key, validIds);
        } else {
            this._chatAgentPending.delete(key);
        }

        if (cleaned > 0) {
            console.info(`Recovery: cleaned ${cleaned} stale entries for key ${key}`);
        }

        return cleaned;
    }

    async createPending(
        chatId: number,
        agentId: string = 'default',
        projectName?: string,
        sessionName?: string
    ): Promise<{ requestId: string; promise: Promise<string | MediaReply> }> {
        const key = this._keyFor(chatId, agentId);

        // Cleanup stale entries
        this._cleanupStaleForKey(key);

        // Check max pending limit
        const existing = this._chatAgentPending.get(key) || [];
        if (existing.length >= MAX_PENDING_PER_KEY) {
            throw new Error(
                `Maximum ${MAX_PENDING_PER_KEY} pending requests per chat/agent. ` +
                'Please wait for existing requests to complete.'
            );
        }

        const requestId = uuidv4();

        // Create promise with external resolve/reject
        let resolveRef: (value: string | MediaReply) => void;
        let rejectRef: (reason: Error) => void;

        const promise = new Promise<string | MediaReply>((resolve, reject) => {
            resolveRef = resolve;
            rejectRef = reject;
        });

        const now = Date.now();
        const pending: PendingRequest = {
            request_id: requestId,
            chat_id: chatId,
            agent_id: agentId,
            resolve: resolveRef!,
            reject: rejectRef!,
            created_at: now,
            last_poll: now,  // Initialize with current time
            project_name: projectName,
            session_name: sessionName,
        };

        this._pending.set(requestId, pending);
        this._promises.set(requestId, promise);

        const newList = [...existing, requestId];
        this._chatAgentPending.set(key, newList);

        return { requestId, promise };
    }

    setMessageId(requestId: string, messageId: number): void {
        const pending = this._pending.get(requestId);
        if (pending) {
            pending.message_id = messageId;
            this._messageToRequest.set(`${pending.chat_id}:${messageId}`, requestId);
        }
    }

    getAgentForMessage(chatId: number, messageId: number): string | undefined {
        const requestId = this._messageToRequest.get(`${chatId}:${messageId}`);
        if (requestId) {
            const pending = this._pending.get(requestId);
            return pending?.agent_id;
        }
        return undefined;
    }

    // ============================================================================
    // Resolution
    // ============================================================================

    resolveByMessageId(
        chatId: number,
        messageId: number,
        replyText: string | MediaReply
    ): boolean {
        const key = `${chatId}:${messageId}`;
        const requestId = this._messageToRequest.get(key);

        if (!requestId) return false;

        const pending = this._pending.get(requestId);
        if (!pending) {
            this._messageToRequest.delete(key);
            return false;
        }

        // Check expired (based on last_poll)
        if (Date.now() - pending.last_poll > this.requestTtl * 1000) {
            console.warn(`resolveByMessageId: request ${requestId} expired (no poll activity)`);
            pending.reject(new Error(`Request expired - no polling activity for ${this.requestTtl}s`));
            this.cleanup(requestId);
            return false;
        }

        // Store reply for later retrieval
        this._resolvedReplies.set(requestId, replyText);

        // Resolve!
        pending.resolve(replyText);
        console.info(`Resolved by messageId: chat=${chatId}, msg=${messageId}, request=${requestId.slice(0, 8)}...`);
        return true;
    }

    resolve(
        chatId: number,
        replyText: string | MediaReply,
        agentId: string = 'default'
    ): boolean {
        const key = this._keyFor(chatId, agentId);
        const requestIds = this._chatAgentPending.get(key);

        if (!requestIds || requestIds.length === 0) return false;

        const requestId = requestIds[0]; // FIFO
        const pending = this._pending.get(requestId);

        if (!pending) {
            // Orphaned - remove and retry
            requestIds.shift();
            if (requestIds.length === 0) {
                this._chatAgentPending.delete(key);
            }
            return this.resolve(chatId, replyText, agentId);
        }

        // Expired (based on last_poll)
        if (Date.now() - pending.last_poll > this.requestTtl * 1000) {
            pending.reject(new Error(`Request expired - no polling activity for ${this.requestTtl}s`));
            this.cleanup(requestId);
            return this.resolve(chatId, replyText, agentId);
        }

        // Store reply for later retrieval
        this._resolvedReplies.set(requestId, replyText);

        // Resolve
        pending.resolve(replyText);
        return true;
    }

    cancel(requestId: string, reason: string = 'Cancelled'): boolean {
        const pending = this._pending.get(requestId);
        if (!pending) return false;

        pending.reject(new Error(reason));
        this.cleanup(requestId);
        return true;
    }

    cleanup(requestId: string): void {
        const pending = this._pending.get(requestId);
        if (!pending) return;

        this._pending.delete(requestId);
        this._choices.delete(requestId);

        // Remove from chat/agent queue
        const key = this._keyFor(pending.chat_id, pending.agent_id);
        const queue = this._chatAgentPending.get(key);
        if (queue) {
            const idx = queue.indexOf(requestId);
            if (idx !== -1) {
                queue.splice(idx, 1);
                if (queue.length === 0) {
                    this._chatAgentPending.delete(key);
                }
            }
        }

        // Remove message mapping
        if (pending.message_id) {
            this._messageToRequest.delete(`${pending.chat_id}:${pending.message_id}`);
        }

        // Remove promise
        this._promises.delete(requestId);

        // Remove waiting session
        this.removeWaitingSessionByRequestId(requestId);

        // Note: We don't remove from _resolvedReplies here - let it be retrieved by poll endpoint
    }

    /**
     * Get the resolved reply for a request (if it was resolved)
     */
    getResolvedReply(requestId: string): string | MediaReply | undefined {
        return this._resolvedReplies.get(requestId);
    }

    /**
     * Clear the resolved reply after it's been retrieved
     */
    clearResolvedReply(requestId: string): void {
        this._resolvedReplies.delete(requestId);
    }

    /**
     * Wait for a response with timeout
     */
    async waitForResponse(
        requestId: string,
        timeoutMs: number
    ): Promise<{ status: 'completed' | 'pending' | 'expired'; reply?: string | MediaReply }> {
        const promise = this._promises.get(requestId);

        if (!promise) {
            // Check if already resolved
            const reply = this._resolvedReplies.get(requestId);
            if (reply) {
                this._resolvedReplies.delete(requestId);
                return { status: 'completed', reply };
            }
            return { status: 'expired' };
        }

        const timeoutPromise = new Promise<'timeout'>((resolve) => {
            setTimeout(() => resolve('timeout'), timeoutMs);
        });

        try {
            const result = await Promise.race([promise, timeoutPromise]);

            if (result === 'timeout') {
                return { status: 'pending' };
            }

            // Map button index to choice if applicable
            const choices = this._choices.get(requestId);
            let reply = result;
            if (choices && choices.length > 0 && typeof result === 'string') {
                const idx = parseInt(result, 10);
                if (!isNaN(idx) && idx >= 0 && idx < choices.length) {
                    reply = choices[idx];
                }
            }

            this.cleanup(requestId);
            this._resolvedReplies.delete(requestId);

            return { status: 'completed', reply };
        } catch (error) {
            return { status: 'expired' };
        }
    }

    // ============================================================================
    // Waiting Sessions
    // ============================================================================

    private _sessionKey(chatId: number, projectName: string, sessionName: string): string {
        return `${chatId}:${projectName}:${sessionName}`;
    }

    registerWaitingSession(
        chatId: number,
        projectName: string,
        sessionName: string,
        requestId: string,
        messageId?: number
    ): void {
        const key = this._sessionKey(chatId, projectName, sessionName);
        this._waitingSessions.set(key, {
            chat_id: chatId,
            project_name: projectName,
            session_name: sessionName,
            request_id: requestId,
            message_id: messageId,
            created_at: Date.now(),
            last_poll: Date.now(),
        });
        console.info(`Registered waiting session: ${key}`);
    }

    refreshWaitingSession(
        chatId: number,
        projectName: string,
        sessionName: string
    ): boolean {
        const key = this._sessionKey(chatId, projectName, sessionName);
        const session = this._waitingSessions.get(key);
        if (session) {
            session.last_poll = Date.now();
            return true;
        }
        return false;
    }

    removeWaitingSessionByRequestId(requestId: string): boolean {
        for (const [key, session] of this._waitingSessions.entries()) {
            if (session.request_id === requestId) {
                this._waitingSessions.delete(key);
                console.info(`Removed waiting session by requestId: ${key}`);
                return true;
            }
        }
        return false;
    }

    getWaitingSessions(chatId: number): WaitingSession[] {
        const now = Date.now();
        const sessions: WaitingSession[] = [];

        for (const [key, session] of this._waitingSessions.entries()) {
            if (session.chat_id !== chatId) continue;

            // Check expired
            if (now - session.last_poll > WAITING_SESSION_EXPIRY * 1000) {
                this._waitingSessions.delete(key);
                console.info(`Auto-expired waiting session: ${key}`);
                continue;
            }

            sessions.push(session);
        }

        return sessions;
    }

    cleanupExpiredSessions(): number {
        const now = Date.now();
        let cleaned = 0;

        for (const [key, session] of this._waitingSessions.entries()) {
            if (now - session.last_poll > WAITING_SESSION_EXPIRY * 1000) {
                this._waitingSessions.delete(key);
                console.info(`Expired waiting session: ${key}`);
                cleaned++;
            }
        }

        return cleaned;
    }

    // ============================================================================
    // Expiry & Cleanup
    // ============================================================================

    isExpired(requestId: string): boolean {
        const pending = this._pending.get(requestId);
        if (!pending) return true;
        // Check last_poll instead of created_at for sliding window
        return Date.now() - pending.last_poll > this.requestTtl * 1000;
    }

    cleanupExpired(): number {
        const now = Date.now();
        let cleaned = 0;

        for (const [requestId, pending] of this._pending.entries()) {
            // Check last_poll for sliding window timeout
            if (now - pending.last_poll > this.requestTtl * 1000) {
                pending.reject(new Error(`Request expired - no polling activity for ${this.requestTtl}s`));
                this.cleanup(requestId);
                console.warn(`Expired pending request: ${requestId} (no poll activity for ${this.requestTtl}s)`);
                cleaned++;
            }
        }

        // Cleanup orphaned entries
        for (const [key, queue] of this._chatAgentPending.entries()) {
            const validIds = queue.filter(id => this._pending.has(id));
            if (validIds.length !== queue.length) {
                cleaned += queue.length - validIds.length;
                if (validIds.length > 0) {
                    this._chatAgentPending.set(key, validIds);
                } else {
                    this._chatAgentPending.delete(key);
                }
            }
        }

        return cleaned;
    }

    // ============================================================================
    // Query Methods
    // ============================================================================

    hasPending(chatId: number, agentId: string = 'default'): boolean {
        const key = this._keyFor(chatId, agentId);
        const queue = this._chatAgentPending.get(key);
        if (!queue || queue.length === 0) return false;

        // Check if any are still valid
        for (const requestId of queue) {
            const pending = this._pending.get(requestId);
            if (pending && !this.isExpired(requestId)) {
                return true;
            }
        }
        return false;
    }

    getPendingAgentIds(chatId: number): string[] {
        const agents: string[] = [];
        for (const [key] of this._chatAgentPending.entries()) {
            const [cid, agentId] = key.split(':');
            if (parseInt(cid) === chatId && this.hasPending(chatId, agentId)) {
                agents.push(agentId);
            }
        }
        return agents;
    }

    pendingCount(): number {
        return this._pending.size;
    }
}
