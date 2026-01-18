/**
 * Markdown utilities for Telegram formatting
 */

import telegramifyMarkdown from 'telegramify-markdown';

/**
 * Convert standard Markdown to Telegram MarkdownV2 format
 */
export function formatForTelegram(text: string): { text: string; parseMode: string | undefined } {
    try {
        const formatted = telegramifyMarkdown(text, 'escape');
        return { text: formatted, parseMode: 'MarkdownV2' };
    } catch (error) {
        console.warn('Failed to convert markdown, using plain text:', error);
        return { text, parseMode: undefined };
    }
}

/**
 * Format a message with header (project/session) and reply indicator
 */
export function formatMessage(
    message: string,
    agentId: string,
    waitForReply: boolean = false,
    projectName?: string,
    sessionName?: string
): { text: string; parseMode: string | undefined } {
    const parts: string[] = [];

    // Build header
    const headerParts: string[] = [];

    const displayName = projectName || (agentId !== 'default' ? agentId : null);
    if (displayName) {
        headerParts.push(`🤖 ${displayName}`);
    }

    if (sessionName) {
        headerParts.push(`📋 ${sessionName}`);
    }

    // Add header if there's anything to show
    if (headerParts.length > 0) {
        parts.push(headerParts.join(' • '));
        parts.push('─'.repeat(20)); // Visual separator
    }

    parts.push(message);

    // Add waiting indicator
    if (waitForReply) {
        parts.push('');
        parts.push('⏳ Waiting for your reply...');
    }

    const fullMessage = parts.join('\n');

    // Convert to Telegram MarkdownV2
    return formatForTelegram(fullMessage);
}

/**
 * Map a choice index back to the original choice text
 */
export function mapChoiceIndex(rawReply: string, choices?: string[]): string {
    if (!choices || choices.length === 0) {
        return rawReply;
    }

    const parsed = parseInt(rawReply, 10);
    if (!isNaN(parsed) && parsed >= 0 && parsed < choices.length) {
        return choices[parsed];
    }

    return rawReply;
}
