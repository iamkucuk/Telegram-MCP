/**
 * ClientManager - Multi-tenant Telegram Client Management
 * 
 * Manages multiple TelegramClient instances, one per bot token.
 */

import { TelegramClient } from './telegram-client.js';
import { ResponseManager } from './response-manager.js';
import { MessageStore } from './message-store.js';
import { ClientContext, CLEANUP_INTERVAL } from './utils/types.js';

interface ManagedClient {
    client: TelegramClient;
    responseManager: ResponseManager;
    messageStore: MessageStore;
}

export class ClientManager {
    private clients: Map<string, ManagedClient> = new Map();
    private cleanupInterval?: NodeJS.Timeout;

    async getOrCreateClient(token: string): Promise<ManagedClient> {
        // Check if already exists
        if (this.clients.has(token)) {
            return this.clients.get(token)!;
        }

        console.info(`Creating new TelegramClient for token ...${token.slice(-10)}`);

        // Create new managers
        const responseManager = new ResponseManager();
        const messageStore = new MessageStore();

        // Create client
        const client = new TelegramClient(token, responseManager, messageStore);
        await client.start();

        const managed: ManagedClient = {
            client,
            responseManager,
            messageStore,
        };

        this.clients.set(token, managed);
        console.info(`TelegramClient started for token ...${token.slice(-10)}`);

        return managed;
    }

    startCleanupTask(): void {
        if (this.cleanupInterval) return;

        console.info('Started periodic cleanup task');

        this.cleanupInterval = setInterval(() => {
            let totalCleaned = 0;
            let sessionsCleaned = 0;

            for (const [token, managed] of this.clients.entries()) {
                const cleaned = managed.responseManager.cleanupExpired();
                const sessions = managed.responseManager.cleanupExpiredSessions();

                if (cleaned > 0 || sessions > 0) {
                    console.info(`Cleanup for ...${token.slice(-10)}: ${cleaned} requests, ${sessions} sessions`);
                }

                totalCleaned += cleaned;
                sessionsCleaned += sessions;
            }

            if (totalCleaned > 0 || sessionsCleaned > 0) {
                console.info(`Total cleanup: ${totalCleaned} requests, ${sessionsCleaned} sessions`);
            }
        }, CLEANUP_INTERVAL);
    }

    async shutdownAll(): Promise<void> {
        console.info('Shutting down all clients...');

        // Stop cleanup task
        if (this.cleanupInterval) {
            clearInterval(this.cleanupInterval);
            this.cleanupInterval = undefined;
        }

        // Stop all clients
        for (const [token, managed] of this.clients.entries()) {
            console.info(`Stopping client for ...${token.slice(-10)}`);
            await managed.client.stop();
        }

        this.clients.clear();
        console.info('All clients stopped');
    }

    getActiveTokens(): string[] {
        return Array.from(this.clients.keys()).map(t => `...${t.slice(-10)}`);
    }

    getClientCount(): number {
        return this.clients.size;
    }
}

// ============================================================================
// Global Instance
// ============================================================================

let manager: ClientManager | undefined;

export function getManager(): ClientManager {
    if (!manager) {
        manager = new ClientManager();
    }
    return manager;
}

export async function initManager(): Promise<ClientManager> {
    const mgr = getManager();

    // Check for shared bot token
    const sharedToken = process.env.TELEGRAM_BOT_TOKEN;
    if (sharedToken) {
        console.info('Initializing shared bot from TELEGRAM_BOT_TOKEN');
        await mgr.getOrCreateClient(sharedToken);
    }

    // Start cleanup task
    mgr.startCleanupTask();

    return mgr;
}

export async function shutdownManager(): Promise<void> {
    if (manager) {
        await manager.shutdownAll();
        manager = undefined;
    }
}

// ============================================================================
// Request Context (for HTTP requests)
// ============================================================================

// Store context per async context
const asyncLocalStorage = new Map<number, ClientContext>();
let contextId = 0;

export function getNextContextId(): number {
    return ++contextId;
}

export function setRequestContext(id: number, context: ClientContext): void {
    asyncLocalStorage.set(id, context);
}

export function getRequestContext(id: number): ClientContext | undefined {
    return asyncLocalStorage.get(id);
}

export function clearRequestContext(id: number): void {
    asyncLocalStorage.delete(id);
}
