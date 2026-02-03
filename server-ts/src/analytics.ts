/**
 * Analytics - Persistent metrics tracking for Telegram MCP Server
 * 
 * Tracks all-time statistics that persist across server restarts:
 * - Unique users (chat_ids)
 * - Total requests
 * - Messages sent/received by type
 * - Tool usage
 */

import * as fs from 'fs';
import * as path from 'path';

interface UserStats {
    first_seen: string;
    last_seen: string;
    request_count: number;
}

interface AnalyticsData {
    users: Record<string, UserStats>;
    total_requests: number;
    tool_usage: Record<string, number>;
    messages_sent: Record<string, number>;
    messages_received: Record<string, number>;
}

const DEFAULT_DATA: AnalyticsData = {
    users: {},
    total_requests: 0,
    tool_usage: {},
    messages_sent: {},
    messages_received: {},
};

class Analytics {
    private dataPath: string;
    private data: AnalyticsData;

    constructor(dataPath: string = '/app/data/analytics.json') {
        this.dataPath = dataPath;
        this.data = { ...DEFAULT_DATA };
        this.load();
    }

    private load(): void {
        try {
            if (fs.existsSync(this.dataPath)) {
                const content = fs.readFileSync(this.dataPath, 'utf-8');
                const loaded = JSON.parse(content);
                // Merge with defaults to handle missing fields
                this.data = {
                    ...DEFAULT_DATA,
                    ...loaded,
                    users: loaded.users || {},
                    tool_usage: loaded.tool_usage || {},
                    messages_sent: loaded.messages_sent || {},
                    messages_received: loaded.messages_received || {},
                };
            }
        } catch (error) {
            console.warn('Failed to load analytics data, starting fresh:', error);
        }
    }

    private save(): void {
        try {
            const dir = path.dirname(this.dataPath);
            if (!fs.existsSync(dir)) {
                fs.mkdirSync(dir, { recursive: true });
            }
            fs.writeFileSync(this.dataPath, JSON.stringify(this.data, null, 2));
        } catch (error) {
            console.warn('Failed to save analytics data:', error);
        }
    }

    trackRequest(chatId: number | string, toolName?: string): void {
        const chatIdStr = String(chatId);
        const now = new Date().toISOString();

        this.data.total_requests++;

        if (!this.data.users[chatIdStr]) {
            this.data.users[chatIdStr] = {
                first_seen: now,
                last_seen: now,
                request_count: 1,
            };
        } else {
            this.data.users[chatIdStr].last_seen = now;
            this.data.users[chatIdStr].request_count++;
        }

        if (toolName) {
            this.data.tool_usage[toolName] = (this.data.tool_usage[toolName] || 0) + 1;
        }

        this.save();
    }

    trackMessageSent(type: string = 'text'): void {
        this.data.messages_sent[type] = (this.data.messages_sent[type] || 0) + 1;
        this.save();
    }

    trackMessageReceived(type: string = 'text'): void {
        this.data.messages_received[type] = (this.data.messages_received[type] || 0) + 1;
        this.save();
    }

    getStats(): {
        unique_users: number;
        active_users_24h: number;
        total_requests: number;
        tool_usage: Record<string, number>;
        messages_sent: Record<string, number>;
        messages_received: Record<string, number>;
        total_messages_sent: number;
        total_messages_received: number;
        users_by_activity: Array<{
            chat_id: string;
            request_count: number;
            first_seen: string;
            last_seen: string;
        }>;
    } {
        const users = this.data.users;
        const messagesSent = this.data.messages_sent;
        const messagesReceived = this.data.messages_received;

        // Calculate active users in last 24 hours
        const now = Date.now();
        const twentyFourHoursAgo = now - (24 * 60 * 60 * 1000);
        const activeUsers24h = Object.values(users).filter(user => {
            const lastSeen = new Date(user.last_seen).getTime();
            return lastSeen >= twentyFourHoursAgo;
        }).length;

        // Mask chat IDs for privacy (show only last 4 digits)
        const usersByActivity = Object.entries(users)
            .map(([chatId, data]) => ({
                chat_id: chatId.slice(-4).padStart(chatId.length, '*'),
                request_count: data.request_count,
                first_seen: data.first_seen,
                last_seen: data.last_seen,
            }))
            .sort((a, b) => b.request_count - a.request_count)
            .slice(0, 10);

        return {
            unique_users: Object.keys(users).length,
            active_users_24h: activeUsers24h,
            total_requests: this.data.total_requests,
            tool_usage: this.data.tool_usage,
            messages_sent: messagesSent,
            messages_received: messagesReceived,
            total_messages_sent: Object.values(messagesSent).reduce((a, b) => a + b, 0),
            total_messages_received: Object.values(messagesReceived).reduce((a, b) => a + b, 0),
            users_by_activity: usersByActivity,
        };
    }
}

// Singleton instance
let analyticsInstance: Analytics | null = null;

export function getAnalytics(): Analytics {
    if (!analyticsInstance) {
        const dataPath = process.env.ANALYTICS_PATH || '/app/data/analytics.json';
        analyticsInstance = new Analytics(dataPath);
    }
    return analyticsInstance;
}
