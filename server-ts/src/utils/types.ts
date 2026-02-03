/**
 * Type definitions for Telegram MCP Server
 */

// ============================================================================
// API Types
// ============================================================================

export interface InteractRequest {
    message?: string;
    wait_for_reply?: boolean;
    choices?: string[];
    media_type?: 'photo' | 'video' | 'audio' | 'document';
    media_url?: string;
    media_path?: string;
    media_data?: string;  // base64 encoded file
    media_filename?: string;
}

export interface InteractResponse {
    reply: string | MediaReply | null;
    message_id?: number;
    request_id?: string;
}

export interface MediaReply {
    text?: string;
    media: {
        type: string;
        file_id: string;
        url: string;
    };
}

export interface PollResponse {
    status: 'pending' | 'completed' | 'expired' | 'cancelled';
    reply?: string | MediaReply;
    message?: string;
}

export interface HealthResponse {
    status: string;
    service: string;
    pending_requests: number;
}

export interface StatsResponse {
    unique_users: number;
    total_requests: number;
    tool_usage: Record<string, number>;
    users_by_activity: UserActivity[];
}

export interface UserActivity {
    chat_id_masked: string;
    request_count: number;
    last_seen: number;
}

export interface Message {
    message_id: number;
    chat_id: number;
    text: string;
    direction: 'incoming' | 'outgoing';
    timestamp: number;
    reply_to_message_id?: number;
}

export interface MessagesResponse {
    messages: Message[];
    count: number;
}

// ============================================================================
// Core Types
// ============================================================================

export interface PendingRequest {
    request_id: string;
    chat_id: number;
    agent_id: string;
    resolve: (value: string | MediaReply) => void;
    reject: (reason: Error) => void;
    message_id?: number;
    created_at: number;
    last_poll: number;  // Track last poll time for sliding window timeout
    project_name?: string;
    session_name?: string;
}

export interface WaitingSession {
    chat_id: number;
    project_name: string;
    session_name: string;
    request_id: string;
    message_id?: number;
    created_at: number;
    last_poll: number;
}

export interface ClientContext {
    token: string;
    chat_id?: number;
    agent_id: string;
    project_name?: string;
    session_name?: string;
}

// ============================================================================
// Analytics Types
// ============================================================================

export interface UserAnalytics {
    [chatId: string]: {
        request_count: number;
        first_seen: number;
        last_seen: number;
    };
}

export interface ToolUsage {
    [toolName: string]: number;
}

export interface AnalyticsData {
    users: UserAnalytics;
    tool_usage: ToolUsage;
}

// ============================================================================
// Telegram Types
// ============================================================================

export interface InlineKeyboardButton {
    text: string;
    callback_data: string;
}

export interface InlineKeyboardMarkup {
    inline_keyboard: InlineKeyboardButton[][];
}

export interface BotInfo {
    id: number;
    is_bot: boolean;
    first_name: string;
    username: string;
}

export interface ChatInfo {
    chat_id: number;
    user_id?: number;
    username?: string;
    first_name?: string;
    last_name?: string;
}

// ============================================================================
// Constants
// ============================================================================

export const DEFAULT_REQUEST_TTL = 3600; // 1 hour (sliding window - refreshed on each poll)
export const DEFAULT_TIMEOUT = 300; // 5 minutes  
export const WAITING_SESSION_EXPIRY = 360; // 6 minutes
export const MAX_PENDING_PER_KEY = 10;
export const CLEANUP_INTERVAL = 300000; // 5 minutes in ms
export const POLL_TIMEOUT = 30000; // 30 seconds
