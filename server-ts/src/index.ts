/**
 * Entry point for Telegram MCP Server (TypeScript)
 */

import dotenv from 'dotenv';
import { startServer } from './app.js';

// Load environment variables
dotenv.config();

const PORT = parseInt(process.env.PORT || '8000', 10);

console.info('Starting Telegram MCP Server (TypeScript)...');
console.info(`Port: ${PORT}`);
console.info(`Node version: ${process.version}`);

startServer(PORT).catch((error) => {
    console.error('Failed to start server:', error);
    process.exit(1);
});
