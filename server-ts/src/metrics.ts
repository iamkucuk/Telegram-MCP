/**
 * Prometheus Metrics for Telegram MCP Server
 */

import { Counter, Gauge, Histogram, Registry, collectDefaultMetrics } from 'prom-client';

// Create a custom registry
export const registry = new Registry();

// Collect default metrics (CPU, memory, etc.)
collectDefaultMetrics({ register: registry });

// ============================================================================
// Custom Metrics
// ============================================================================

export const requestCount = new Counter({
    name: 'telegram_mcp_requests_total',
    help: 'Total HTTP requests',
    labelNames: ['endpoint', 'method', 'status'] as const,
    registers: [registry],
});

export const requestLatency = new Histogram({
    name: 'telegram_mcp_request_latency_seconds',
    help: 'Request latency in seconds',
    labelNames: ['endpoint'] as const,
    buckets: [0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
    registers: [registry],
});

export const messagesSent = new Counter({
    name: 'telegram_mcp_messages_sent_total',
    help: 'Total messages sent by type',
    labelNames: ['type'] as const,
    registers: [registry],
});

export const messagesReceived = new Counter({
    name: 'telegram_mcp_messages_received_total',
    help: 'Total messages received by type',
    labelNames: ['type'] as const,
    registers: [registry],
});

export const activeUsers = new Gauge({
    name: 'telegram_mcp_active_users',
    help: 'Number of unique active users',
    registers: [registry],
});

export const totalRequests = new Gauge({
    name: 'telegram_mcp_total_requests',
    help: 'Total number of requests across all users',
    registers: [registry],
});

export const activeUsers24h = new Gauge({
    name: 'telegram_mcp_active_users_24h',
    help: 'Users active in the last 24 hours',
    registers: [registry],
});

// All-time counters (persist across restarts)
export const totalMessagesSentAlltime = new Gauge({
    name: 'telegram_mcp_total_messages_sent_alltime',
    help: 'Total messages sent to Telegram (all-time, persisted)',
    registers: [registry],
});

export const totalMessagesReceivedAlltime = new Gauge({
    name: 'telegram_mcp_total_messages_received_alltime',
    help: 'Total messages received from Telegram (all-time, persisted)',
    registers: [registry],
});

export const buttonChoices = new Counter({
    name: 'telegram_mcp_button_choices_total',
    help: 'Total messages with button choices',
    registers: [registry],
});

export const waitForReply = new Counter({
    name: 'telegram_mcp_wait_for_reply_total',
    help: 'wait_for_reply calls by result',
    labelNames: ['result'] as const,
    registers: [registry],
});

export const toolUsage = new Counter({
    name: 'telegram_mcp_tool_usage_total',
    help: 'Tool invocations by tool name',
    labelNames: ['tool'] as const,
    registers: [registry],
});

// ============================================================================
// Helper Functions
// ============================================================================

export function trackRequest(
    endpoint: string,
    method: string,
    statusCode: number,
    duration: number
): void {
    requestCount.labels(endpoint, method, String(statusCode)).inc();
    requestLatency.labels(endpoint).observe(duration);
}

export function trackMessageSent(type: string): void {
    messagesSent.labels(type).inc();
    // Also track in persistent analytics
    import('./analytics.js').then(({ getAnalytics }) => getAnalytics().trackMessageSent(type));
}

export function trackMessageReceived(type: string): void {
    messagesReceived.labels(type).inc();
    // Also track in persistent analytics
    import('./analytics.js').then(({ getAnalytics }) => getAnalytics().trackMessageReceived(type));
}

export function trackButtonChoices(): void {
    buttonChoices.inc();
}

export function trackWaitForReply(result: 'completed' | 'cancelled' | 'timeout'): void {
    waitForReply.labels(result).inc();
}

export function trackToolUsage(tool: string): void {
    toolUsage.labels(tool).inc();
}

export function updateUserStats(
    uniqueUsers: number,
    totalReqs: number,
    totalMsgSent: number = 0,
    totalMsgReceived: number = 0,
    usersActive24h: number = 0
): void {
    activeUsers.set(uniqueUsers);
    totalRequests.set(totalReqs);
    totalMessagesSentAlltime.set(totalMsgSent);
    totalMessagesReceivedAlltime.set(totalMsgReceived);
    activeUsers24h.set(usersActive24h);
}
