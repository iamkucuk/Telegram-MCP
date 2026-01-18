/**
 * MessageStore - Stores message history per chat
 * 
 * Simple in-memory store with max messages per chat limit.
 */

import { Message } from './utils/types.js';

const MAX_MESSAGES_PER_CHAT = 100;

export class MessageStore {
    private messages: Map<number, Message[]> = new Map();

    addIncoming(
        chatId: number,
        messageId: number,
        text: string,
        replyToMessageId?: number
    ): void {
        this._add(chatId, {
            message_id: messageId,
            chat_id: chatId,
            text,
            direction: 'incoming',
            timestamp: Date.now(),
            reply_to_message_id: replyToMessageId,
        });
    }

    addOutgoing(
        chatId: number,
        messageId: number,
        text: string
    ): void {
        this._add(chatId, {
            message_id: messageId,
            chat_id: chatId,
            text,
            direction: 'outgoing',
            timestamp: Date.now(),
        });
    }

    private _add(chatId: number, message: Message): void {
        let chatMessages = this.messages.get(chatId);
        if (!chatMessages) {
            chatMessages = [];
            this.messages.set(chatId, chatMessages);
        }

        chatMessages.push(message);

        // Limit size
        if (chatMessages.length > MAX_MESSAGES_PER_CHAT) {
            chatMessages.shift();
        }
    }

    getMessages(chatId: number, limit: number = 10): Message[] {
        const chatMessages = this.messages.get(chatId) || [];
        // Return last N messages, newest first
        return chatMessages.slice(-limit).reverse();
    }

    cleanupOld(maxAgeMs: number): number {
        const now = Date.now();
        let cleaned = 0;

        for (const [chatId, messages] of this.messages.entries()) {
            const filtered = messages.filter(m => now - m.timestamp < maxAgeMs);
            if (filtered.length !== messages.length) {
                cleaned += messages.length - filtered.length;
                if (filtered.length > 0) {
                    this.messages.set(chatId, filtered);
                } else {
                    this.messages.delete(chatId);
                }
            }
        }

        return cleaned;
    }
}
