// Pure, zero-dependency, safe Markdown AST parser for Raman AI responses.
// Compatible with React Native & plain Node (`node --test`). Never emits HTML or executes scripts.

export type InlineNode =
  | { type: 'text'; value: string }
  | { type: 'bold'; children: InlineNode[] }
  | { type: 'italic'; children: InlineNode[] }
  | { type: 'bold_italic'; children: InlineNode[] }
  | { type: 'strike'; children: InlineNode[] }
  | { type: 'code'; value: string }
  | { type: 'math'; value: string };

export type ListItem = {
  ordered: boolean;
  number?: number;
  indent: number;
  children: InlineNode[];
};

export type BlockNode =
  | { type: 'heading'; level: 1 | 2 | 3 | 4; children: InlineNode[] }
  | { type: 'paragraph'; children: InlineNode[] }
  | { type: 'list'; ordered: boolean; items: ListItem[] }
  | { type: 'blockquote'; children: InlineNode[] }
  | { type: 'code_block'; language: string; value: string }
  | { type: 'math_block'; value: string }
  | { type: 'hr' };

/**
 * Safely closes incomplete Markdown markers that appear mid-stream or on token truncation
 * so formatting stays stable instead of exposing raw `**` or unclosed fences.
 */
export function stabilizeStreamingMarkdown(raw: string): string {
  if (!raw) return '';
  let s = raw.replace(/\r\n/g, '\n');

  // If a fenced code block is still open, close it silently for rendering.
  const fenceMatches = s.match(/^```/gm) || [];
  if (fenceMatches.length % 2 === 1) {
    s = `${s}\n\`\`\``;
  }

  // Outside code fences, close dangling inline tokens per line/paragraph.
  const segments = s.split(/(```[\s\S]*?```)/g);
  for (let i = 0; i < segments.length; i += 2) {
    let seg = segments[i];
    // Close dangling inline block math $$ ...
    if (((seg.match(/\$\$/g) || []).length % 2) === 1) {
      seg = `${seg}$$`;
    }
    // Close dangling single backtick inline code.
    if (((seg.match(/(?<!`)`(?!`)/g) || []).length % 2) === 1) {
      seg = `${seg}\``;
    }
    // Close dangling bold-italic (***), bold (**), italic (*) when at the end of incomplete text.
    const triCount = (seg.match(/\*\*\*/g) || []).length;
    if (triCount % 2 === 1) {
      seg = `${seg}***`;
    } else {
      const boldCount = (seg.match(/\*\*/g) || []).length;
      if (boldCount % 2 === 1) {
        seg = `${seg}**`;
      }
      // Count remaining single * not part of ** and not bullet markers at start of line.
      const withoutBoldAndBullets = seg
        .replace(/\*\*/g, '')
        .replace(/^\s*\*\s+/gm, '');
      if (((withoutBoldAndBullets.match(/\*/g) || []).length % 2) === 1) {
        seg = `${seg}*`;
      }
    }
    segments[i] = seg;
  }

  return segments.join('');
}

/**
 * Parse inline Markdown inside a single block (headings, paragraphs, list items, quotes).
 * Never treats currency amounts like "$10" or "$5 and $10" as math.
 */
export function parseInlineMarkdown(input: string): InlineNode[] {
  const nodes: InlineNode[] = [];
  const text = input || '';
  let i = 0;

  const pushText = (val: string) => {
    if (!val) return;
    const prev = nodes[nodes.length - 1];
    if (prev && prev.type === 'text') prev.value += val;
    else nodes.push({ type: 'text', value: val });
  };

  while (i < text.length) {
    const ch = text[i];

    // Escaped markdown characters: \* \_ \` \\
    if (ch === '\\' && i + 1 < text.length && '*_`~[]\\$'.includes(text[i + 1])) {
      pushText(text[i + 1]);
      i += 2;
      continue;
    }

    // Inline code: `code`
    if (ch === '`') {
      const close = text.indexOf('`', i + 1);
      if (close > i + 1) {
        nodes.push({ type: 'code', value: text.slice(i + 1, close) });
        i = close + 1;
        continue;
      }
    }

    // Inline math: $expr$ (must not start/end with space, must contain non-digit math content)
    if (ch === '$' && text[i + 1] !== '$' && text[i + 1] && text[i + 1] !== ' ') {
      const close = text.indexOf('$', i + 1);
      if (close > i + 1 && text[close - 1] !== ' ') {
        const expr = text.slice(i + 1, close);
        const looksLikeCurrency = /^\d[\d,.]*$/.test(expr);
        const hasNewline = expr.includes('\n');
        if (!looksLikeCurrency && !hasNewline && expr.length <= 120) {
          nodes.push({ type: 'math', value: expr });
          i = close + 1;
          continue;
        }
      }
    }

    // Bold + italic: ***text***
    if (text.startsWith('***', i)) {
      const close = text.indexOf('***', i + 3);
      if (close > i + 3) {
        nodes.push({ type: 'bold_italic', children: parseInlineMarkdown(text.slice(i + 3, close)) });
        i = close + 3;
        continue;
      }
    }

    // Bold: **text** or __text__
    if (text.startsWith('**', i)) {
      const close = text.indexOf('**', i + 2);
      if (close > i + 2) {
        nodes.push({ type: 'bold', children: parseInlineMarkdown(text.slice(i + 2, close)) });
        i = close + 2;
        continue;
      }
    }
    if (text.startsWith('__', i)) {
      const close = text.indexOf('__', i + 2);
      if (close > i + 2) {
        nodes.push({ type: 'bold', children: parseInlineMarkdown(text.slice(i + 2, close)) });
        i = close + 2;
        continue;
      }
    }

    // Strikethrough: ~~text~~
    if (text.startsWith('~~', i)) {
      const close = text.indexOf('~~', i + 2);
      if (close > i + 2) {
        nodes.push({ type: 'strike', children: parseInlineMarkdown(text.slice(i + 2, close)) });
        i = close + 2;
        continue;
      }
    }

    // Italic: *text* (avoid matching bare multiplication "a * b")
    if (ch === '*' && text[i + 1] && text[i + 1] !== ' ' && text[i + 1] !== '*') {
      const close = findClosingSingle(text, i + 1, '*');
      if (close > i + 1) {
        nodes.push({ type: 'italic', children: parseInlineMarkdown(text.slice(i + 1, close)) });
        i = close + 1;
        continue;
      }
    }

    // Italic: _text_ (word-boundary aware so snake_case_ids stay intact)
    const prevCh = i > 0 ? text[i - 1] : '';
    const isPrevWord = /[A-Za-z0-9]/.test(prevCh);
    if (ch === '_' && !isPrevWord && text[i + 1] && text[i + 1] !== ' ' && text[i + 1] !== '_') {
      const close = findClosingSingle(text, i + 1, '_', true);
      if (close > i + 1) {
        nodes.push({ type: 'italic', children: parseInlineMarkdown(text.slice(i + 1, close)) });
        i = close + 1;
        continue;
      }
    }

    pushText(ch);
    i += 1;
  }

  return nodes;
}

function findClosingSingle(text: string, start: number, marker: '*' | '_', boundary = false): number {
  let idx = start;
  while (idx < text.length) {
    const ch = text[idx];
    if (ch === '\\') {
      idx += 2;
      continue;
    }
    if (ch === marker && text[idx - 1] !== ' ' && text[idx + 1] !== marker && text[idx - 1] !== marker) {
      if (!boundary || idx + 1 >= text.length || !/[A-Za-z0-9]/.test(text[idx + 1])) {
        return idx;
      }
    }
    idx += 1;
  }
  return -1;
}

const HR_RE = /^\s*(?:---+|\*\*\*+|___+)\s*$/;
const HEADING_RE = /^\s*(#{1,4})\s+(.*?)\s*#*\s*$/;
const UL_RE = /^(\s*)(?:[-*•])\s+(.*)$/;
const OL_RE = /^(\s*)(\d+)[.)]\s+(.*)$/;
const QUOTE_RE = /^\s*>\s?(.*)$/;
const FENCE_RE = /^\s*```([\w+-]*)\s*$/;

/**
 * Parse a complete or streaming Markdown document into structured block AST nodes.
 */
export function parseMarkdown(raw: string, options: { streaming?: boolean } = {}): BlockNode[] {
  const source = (options.streaming !== false ? stabilizeStreamingMarkdown(raw) : (raw || '').replace(/\r\n/g, '\n')).trim();
  if (!source) return [];

  const lines = source.split('\n');
  const blocks: BlockNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Skip blank lines
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Fenced code block
    const fence = line.match(FENCE_RE);
    if (fence) {
      const language = fence[1] || '';
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // skip closing fence
      blocks.push({ type: 'code_block', language, value: codeLines.join('\n') });
      continue;
    }

    // Display math block: $$ ... $$
    if (line.trim().startsWith('$$')) {
      const trimmed = line.trim();
      if (trimmed.length > 4 && trimmed.endsWith('$$')) {
        blocks.push({ type: 'math_block', value: trimmed.slice(2, -2).trim() });
        i += 1;
        continue;
      }
      const mathLines: string[] = [];
      const firstRest = trimmed.slice(2).trim();
      if (firstRest) mathLines.push(firstRest);
      i += 1;
      while (i < lines.length && !lines[i].trim().endsWith('$$')) {
        mathLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) {
        const last = lines[i].trim().slice(0, -2).trim();
        if (last) mathLines.push(last);
        i += 1;
      }
      blocks.push({ type: 'math_block', value: mathLines.join('\n').trim() });
      continue;
    }

    // Horizontal rule
    if (HR_RE.test(line)) {
      blocks.push({ type: 'hr' });
      i += 1;
      continue;
    }

    // Heading
    const heading = line.match(HEADING_RE);
    if (heading) {
      const level = Math.min(4, heading[1].length) as 1 | 2 | 3 | 4;
      blocks.push({ type: 'heading', level, children: parseInlineMarkdown(heading[2]) });
      i += 1;
      continue;
    }

    // Blockquote
    if (QUOTE_RE.test(line)) {
      const qLines: string[] = [];
      while (i < lines.length) {
        const qm = lines[i].match(QUOTE_RE);
        if (!qm) break;
        qLines.push(qm[1]);
        i += 1;
      }
      blocks.push({ type: 'blockquote', children: parseInlineMarkdown(qLines.join(' ').trim()) });
      continue;
    }

    // Unordered or ordered list
    const ulFirst = line.match(UL_RE);
    const olFirst = line.match(OL_RE);
    if (ulFirst || olFirst) {
      const ordered = Boolean(olFirst);
      const items: ListItem[] = [];
      while (i < lines.length) {
        const ul = lines[i].match(UL_RE);
        const ol = lines[i].match(OL_RE);
        if (!ul && !ol) break;
        if (ul) {
          items.push({
            ordered: false,
            indent: Math.min(2, Math.floor(ul[1].length / 2)),
            children: parseInlineMarkdown(ul[2].trim()),
          });
        } else if (ol) {
          items.push({
            ordered: true,
            number: Number(ol[2]),
            indent: Math.min(2, Math.floor(ol[1].length / 2)),
            children: parseInlineMarkdown(ol[3].trim()),
          });
        }
        i += 1;
      }
      blocks.push({ type: 'list', ordered, items });
      continue;
    }

    // Paragraph (join consecutive plain lines until blank or new block starter)
    const pLines: string[] = [line.trim()];
    i += 1;
    while (
      i < lines.length &&
      lines[i].trim() &&
      !HR_RE.test(lines[i]) &&
      !HEADING_RE.test(lines[i]) &&
      !UL_RE.test(lines[i]) &&
      !OL_RE.test(lines[i]) &&
      !QUOTE_RE.test(lines[i]) &&
      !FENCE_RE.test(lines[i]) &&
      !lines[i].trim().startsWith('$$')
    ) {
      pLines.push(lines[i].trim());
      i += 1;
    }
    blocks.push({ type: 'paragraph', children: parseInlineMarkdown(pLines.join(' ')) });
  }

  return blocks;
}

/** Light, safe LaTeX-symbol formatter for math spans displayed in native Text. */
export function formatMathExpression(expr: string): string {
  return expr
    .replace(/\\times/g, '×')
    .replace(/\\div/g, '÷')
    .replace(/\\pm/g, '±')
    .replace(/\\le(?:q)?/g, '≤')
    .replace(/\\ge(?:q)?/g, '≥')
    .replace(/\\ne(?:q)?/g, '≠')
    .replace(/\\approx/g, '≈')
    .replace(/\\rightarrow|\\to/g, '→')
    .replace(/\\leftarrow/g, '←')
    .replace(/\\Rightarrow/g, '⇒')
    .replace(/\\cdot/g, '·')
    .replace(/\\infty/g, '∞')
    .replace(/\\alpha/g, 'α')
    .replace(/\\beta/g, 'β')
    .replace(/\\pi/g, 'π')
    .replace(/\\frac\{([^}]+)\}\{([^}]+)\}/g, '($1)/($2)')
    .replace(/\\sqrt\{([^}]+)\}/g, '√($1)')
    .replace(/\s+/g, ' ')
    .trim();
}
