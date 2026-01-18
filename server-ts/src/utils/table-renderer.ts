/**
 * Table Renderer - Renders markdown tables as PNG images
 */

import { createCanvas, registerFont, CanvasRenderingContext2D } from 'canvas';

// Configuration
const TABLE_CONFIG = {
    padding: 16,
    cellPadding: 12,
    fontSize: 16,
    headerFontSize: 16,
    fontFamily: 'sans-serif',
    backgroundColor: '#1a1a2e',
    headerBackgroundColor: '#16213e',
    textColor: '#e0e0e0',
    headerTextColor: '#ffffff',
    borderColor: '#3a3a5e',
    borderWidth: 1,
    minCellWidth: 80,
    maxTableWidth: 800,
};

interface TableCell {
    text: string;
    isHeader: boolean;
}

interface ParsedTable {
    headers: string[];
    rows: string[][];
    alignments: ('left' | 'center' | 'right')[];
}

/**
 * Remove markdown escape characters (backslashes before special chars)
 */
function unescapeMarkdown(text: string): string {
    // Remove backslash escapes for common markdown special characters
    return text.replace(/\\([_*\[\]()~`>#+=|{}.!-])/g, '$1');
}

/**
 * Parse a markdown table into structured data
 */
function parseMarkdownTable(markdown: string): ParsedTable | null {
    // Unescape markdown before parsing
    const unescaped = unescapeMarkdown(markdown);
    const lines = unescaped.trim().split('\n').filter(line => line.trim());

    if (lines.length < 2) return null;

    // Parse header row
    const headerLine = lines[0];
    const headers = headerLine
        .split('|')
        .map(cell => cell.trim())
        .filter(cell => cell.length > 0);

    if (headers.length === 0) return null;

    // Parse separator row (determines alignment)
    const separatorLine = lines[1];
    if (!separatorLine.includes('-')) return null;

    const alignments: ('left' | 'center' | 'right')[] = separatorLine
        .split('|')
        .map(cell => cell.trim())
        .filter(cell => cell.length > 0)
        .map(cell => {
            if (cell.startsWith(':') && cell.endsWith(':')) return 'center';
            if (cell.endsWith(':')) return 'right';
            return 'left';
        });

    // Parse data rows
    const rows: string[][] = [];
    for (let i = 2; i < lines.length; i++) {
        const row = lines[i]
            .split('|')
            .map(cell => cell.trim())
            .filter(cell => cell.length > 0);
        if (row.length > 0) {
            rows.push(row);
        }
    }

    return { headers, rows, alignments };
}

// Thresholds for hybrid table rendering
const SMALL_TABLE_MAX_ROWS = 3;
const SMALL_TABLE_MAX_COLS = 4;
const MAX_TABLE_WIDTH = 45; // Max characters width to avoid line wrapping in Telegram

/**
 * Check if a table is small enough for Unicode rendering
 * Takes into account row/col count AND total width
 */
export function isSmallTable(markdown: string): boolean {
    const table = parseMarkdownTable(markdown);
    if (!table) return false;

    // Check row/column counts
    if (table.rows.length > SMALL_TABLE_MAX_ROWS || table.headers.length > SMALL_TABLE_MAX_COLS) {
        return false;
    }

    // Calculate total width
    const colWidths: number[] = [];
    for (let col = 0; col < table.headers.length; col++) {
        let maxWidth = table.headers[col].length;
        for (const row of table.rows) {
            if (col < row.length) {
                maxWidth = Math.max(maxWidth, row[col].length);
            }
        }
        colWidths.push(maxWidth);
    }

    // Total width = sum of column widths + borders (| per column) + padding (2 spaces per cell)
    const totalWidth = colWidths.reduce((sum, w) => sum + w + 3, 0) + 1; // +3 for " | ", +1 for final |

    return totalWidth <= MAX_TABLE_WIDTH;
}

/**
 * Convert markdown table to Unicode box drawing format
 */
export function convertTableToUnicode(markdown: string): string | null {
    const table = parseMarkdownTable(markdown);
    if (!table) return null;

    // Calculate column widths
    const colWidths: number[] = [];
    for (let col = 0; col < table.headers.length; col++) {
        let maxWidth = table.headers[col].length;
        for (const row of table.rows) {
            if (col < row.length) {
                maxWidth = Math.max(maxWidth, row[col].length);
            }
        }
        colWidths.push(maxWidth);
    }

    // Box drawing characters
    const BOX = {
        TL: '┌', T: '─', TC: '┬', TR: '┐',
        L: '│', C: '│', R: '│',
        ML: '├', M: '─', MC: '┼', MR: '┤',
        BL: '└', B: '─', BC: '┴', BR: '┘',
    };

    const lines: string[] = [];

    // Helper to pad cell content
    const padCell = (text: string, width: number, align: 'left' | 'center' | 'right'): string => {
        const padding = width - text.length;
        if (align === 'center') {
            const left = Math.floor(padding / 2);
            const right = padding - left;
            return ' '.repeat(left) + text + ' '.repeat(right);
        } else if (align === 'right') {
            return ' '.repeat(padding) + text;
        }
        return text + ' '.repeat(padding);
    };

    // Top border
    lines.push(
        BOX.TL +
        colWidths.map(w => BOX.T.repeat(w + 2)).join(BOX.TC) +
        BOX.TR
    );

    // Header row
    const headerCells = table.headers.map((h, i) =>
        ' ' + padCell(h, colWidths[i], table.alignments[i] || 'left') + ' '
    );
    lines.push(BOX.L + headerCells.join(BOX.C) + BOX.R);

    // Header separator
    lines.push(
        BOX.ML +
        colWidths.map(w => BOX.M.repeat(w + 2)).join(BOX.MC) +
        BOX.MR
    );

    // Data rows
    for (const row of table.rows) {
        const cells = colWidths.map((w, i) => {
            const text = i < row.length ? row[i] : '';
            return ' ' + padCell(text, w, table.alignments[i] || 'left') + ' ';
        });
        lines.push(BOX.L + cells.join(BOX.C) + BOX.R);
    }

    // Bottom border
    lines.push(
        BOX.BL +
        colWidths.map(w => BOX.B.repeat(w + 2)).join(BOX.BC) +
        BOX.BR
    );

    return lines.join('\n');
}

/**
 * Measure text width using canvas
 */
function measureText(ctx: CanvasRenderingContext2D, text: string, fontSize: number): number {
    ctx.font = `${fontSize}px ${TABLE_CONFIG.fontFamily}`;
    return ctx.measureText(text).width;
}

/**
 * Calculate column widths based on content
 */
function calculateColumnWidths(
    ctx: CanvasRenderingContext2D,
    table: ParsedTable
): number[] {
    const widths: number[] = [];

    // Initialize with header widths
    for (let col = 0; col < table.headers.length; col++) {
        let maxWidth = measureText(ctx, table.headers[col], TABLE_CONFIG.headerFontSize);

        // Check all rows for this column
        for (const row of table.rows) {
            if (col < row.length) {
                const cellWidth = measureText(ctx, row[col], TABLE_CONFIG.fontSize);
                maxWidth = Math.max(maxWidth, cellWidth);
            }
        }

        widths.push(Math.max(maxWidth + TABLE_CONFIG.cellPadding * 2, TABLE_CONFIG.minCellWidth));
    }

    return widths;
}

/**
 * Render a table as a PNG buffer
 */
export function renderTableAsImage(markdown: string): Buffer | null {
    const table = parseMarkdownTable(markdown);
    if (!table) return null;

    // Create temporary canvas to measure
    const tempCanvas = createCanvas(100, 100);
    const tempCtx = tempCanvas.getContext('2d');

    // Calculate dimensions
    const columnWidths = calculateColumnWidths(tempCtx, table);
    const totalWidth = columnWidths.reduce((a, b) => a + b, 0) + TABLE_CONFIG.padding * 2;
    const rowHeight = TABLE_CONFIG.fontSize + TABLE_CONFIG.cellPadding * 2;
    const headerHeight = TABLE_CONFIG.headerFontSize + TABLE_CONFIG.cellPadding * 2;
    const totalHeight = headerHeight + (table.rows.length * rowHeight) + TABLE_CONFIG.padding * 2;

    // Create actual canvas
    const canvas = createCanvas(totalWidth, totalHeight);
    const ctx = canvas.getContext('2d');

    // Draw background
    ctx.fillStyle = TABLE_CONFIG.backgroundColor;
    ctx.fillRect(0, 0, totalWidth, totalHeight);

    let y = TABLE_CONFIG.padding;

    // Draw header row
    ctx.fillStyle = TABLE_CONFIG.headerBackgroundColor;
    ctx.fillRect(TABLE_CONFIG.padding, y, totalWidth - TABLE_CONFIG.padding * 2, headerHeight);

    ctx.fillStyle = TABLE_CONFIG.headerTextColor;
    ctx.font = `bold ${TABLE_CONFIG.headerFontSize}px ${TABLE_CONFIG.fontFamily}`;

    let x = TABLE_CONFIG.padding;
    for (let col = 0; col < table.headers.length; col++) {
        const cellWidth = columnWidths[col];
        const text = table.headers[col];
        const textWidth = ctx.measureText(text).width;

        // Apply alignment
        let textX = x + TABLE_CONFIG.cellPadding;
        if (table.alignments[col] === 'center') {
            textX = x + (cellWidth - textWidth) / 2;
        } else if (table.alignments[col] === 'right') {
            textX = x + cellWidth - textWidth - TABLE_CONFIG.cellPadding;
        }

        ctx.fillText(text, textX, y + TABLE_CONFIG.cellPadding + TABLE_CONFIG.headerFontSize * 0.8);

        // Draw vertical border
        if (col > 0) {
            ctx.strokeStyle = TABLE_CONFIG.borderColor;
            ctx.lineWidth = TABLE_CONFIG.borderWidth;
            ctx.beginPath();
            ctx.moveTo(x, y);
            ctx.lineTo(x, totalHeight - TABLE_CONFIG.padding);
            ctx.stroke();
        }

        x += cellWidth;
    }

    y += headerHeight;

    // Draw horizontal line after header
    ctx.strokeStyle = TABLE_CONFIG.borderColor;
    ctx.lineWidth = TABLE_CONFIG.borderWidth * 2;
    ctx.beginPath();
    ctx.moveTo(TABLE_CONFIG.padding, y);
    ctx.lineTo(totalWidth - TABLE_CONFIG.padding, y);
    ctx.stroke();

    // Draw data rows
    ctx.font = `${TABLE_CONFIG.fontSize}px ${TABLE_CONFIG.fontFamily}`;
    ctx.fillStyle = TABLE_CONFIG.textColor;

    for (let rowIdx = 0; rowIdx < table.rows.length; rowIdx++) {
        const row = table.rows[rowIdx];

        // Alternate row background
        if (rowIdx % 2 === 1) {
            ctx.fillStyle = 'rgba(255, 255, 255, 0.03)';
            ctx.fillRect(TABLE_CONFIG.padding, y, totalWidth - TABLE_CONFIG.padding * 2, rowHeight);
        }

        ctx.fillStyle = TABLE_CONFIG.textColor;
        x = TABLE_CONFIG.padding;

        for (let col = 0; col < table.headers.length; col++) {
            const cellWidth = columnWidths[col];
            const text = col < row.length ? row[col] : '';
            const textWidth = ctx.measureText(text).width;

            // Apply alignment
            let textX = x + TABLE_CONFIG.cellPadding;
            if (table.alignments[col] === 'center') {
                textX = x + (cellWidth - textWidth) / 2;
            } else if (table.alignments[col] === 'right') {
                textX = x + cellWidth - textWidth - TABLE_CONFIG.cellPadding;
            }

            ctx.fillText(text, textX, y + TABLE_CONFIG.cellPadding + TABLE_CONFIG.fontSize * 0.8);
            x += cellWidth;
        }

        y += rowHeight;

        // Draw horizontal line
        if (rowIdx < table.rows.length - 1) {
            ctx.strokeStyle = TABLE_CONFIG.borderColor;
            ctx.lineWidth = TABLE_CONFIG.borderWidth;
            ctx.beginPath();
            ctx.moveTo(TABLE_CONFIG.padding, y);
            ctx.lineTo(totalWidth - TABLE_CONFIG.padding, y);
            ctx.stroke();
        }
    }

    // Draw outer border
    ctx.strokeStyle = TABLE_CONFIG.borderColor;
    ctx.lineWidth = TABLE_CONFIG.borderWidth * 2;
    ctx.strokeRect(
        TABLE_CONFIG.padding,
        TABLE_CONFIG.padding,
        totalWidth - TABLE_CONFIG.padding * 2,
        totalHeight - TABLE_CONFIG.padding * 2
    );

    return canvas.toBuffer('image/png');
}

/**
 * Check if text contains a markdown table
 */
export function containsMarkdownTable(text: string): boolean {
    const lines = text.split('\n');
    for (let i = 0; i < lines.length - 1; i++) {
        const line = lines[i];
        const nextLine = lines[i + 1];

        // Check if line looks like table header and next line is separator
        if (line.includes('|') && nextLine.includes('|') && nextLine.includes('-')) {
            return true;
        }
    }
    return false;
}

/**
 * Extract table and non-table parts from text
 */
export function extractTableFromText(text: string): { beforeTable: string; tableMarkdown: string; afterTable: string } | null {
    const lines = text.split('\n');
    let tableStart = -1;
    let tableEnd = -1;

    for (let i = 0; i < lines.length - 1; i++) {
        const line = lines[i];
        const nextLine = lines[i + 1];

        if (line.includes('|') && nextLine.includes('|') && nextLine.includes('-') && tableStart === -1) {
            tableStart = i;
        }
    }

    if (tableStart === -1) return null;

    // Find table end (first line after separator that doesn't contain |)
    tableEnd = tableStart + 2; // At least header + separator
    for (let i = tableStart + 2; i < lines.length; i++) {
        if (lines[i].includes('|')) {
            tableEnd = i + 1;
        } else {
            break;
        }
    }

    return {
        beforeTable: lines.slice(0, tableStart).join('\n').trim(),
        tableMarkdown: lines.slice(tableStart, tableEnd).join('\n'),
        afterTable: lines.slice(tableEnd).join('\n').trim(),
    };
}

/**
 * Table segment - either text or table
 */
export interface TableSegment {
    type: 'text' | 'table';
    content: string;
}

/**
 * Extract all tables and text segments from a message
 */
export function extractAllTables(text: string): TableSegment[] {
    const segments: TableSegment[] = [];
    const lines = text.split('\n');

    let currentTextStart = 0;
    let i = 0;

    while (i < lines.length - 1) {
        const line = lines[i];
        const nextLine = lines[i + 1];

        // Check if this is start of a table
        if (line.includes('|') && nextLine.includes('|') && nextLine.includes('-')) {
            // Add text before table
            if (i > currentTextStart) {
                const textContent = lines.slice(currentTextStart, i).join('\n').trim();
                if (textContent) {
                    segments.push({ type: 'text', content: textContent });
                }
            }

            // Find table end
            let tableEnd = i + 2;
            for (let j = i + 2; j < lines.length; j++) {
                if (lines[j].includes('|')) {
                    tableEnd = j + 1;
                } else {
                    break;
                }
            }

            // Add table
            const tableContent = lines.slice(i, tableEnd).join('\n');
            segments.push({ type: 'table', content: tableContent });

            i = tableEnd;
            currentTextStart = tableEnd;
        } else {
            i++;
        }
    }

    // Add remaining text
    if (currentTextStart < lines.length) {
        const textContent = lines.slice(currentTextStart).join('\n').trim();
        if (textContent) {
            segments.push({ type: 'text', content: textContent });
        }
    }

    return segments;
}
