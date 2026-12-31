// Raman Markdown AST parser & streaming stabilizer regression tests.
// Plain Node, zero network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  formatMathExpression,
  parseInlineMarkdown,
  parseMarkdown,
  stabilizeStreamingMarkdown,
} from '../src/utils/markdown.ts';

test('1. headings h1-h4, paragraphs, blockquote and horizontal rule', () => {
  const md = [
    '# Title',
    '## Subtitle',
    '### Section',
    '#### Note',
    '',
    'First paragraph line.',
    '',
    '> A helpful quote.',
    '',
    '---',
  ].join('\n');
  const blocks = parseMarkdown(md);
  assert.deepEqual(
    blocks.map((b) => b.type),
    ['heading', 'heading', 'heading', 'heading', 'paragraph', 'blockquote', 'hr'],
  );
  assert.deepEqual(
    blocks.slice(0, 4).map((b) => b.level),
    [1, 2, 3, 4],
  );
});

test('2. inline formatting: bold, italic, bold_italic, strike, code, escaped chars', () => {
  const nodes = parseInlineMarkdown('Use **bold**, *italic*, ***both***, ~~old~~, `grow`, and \\*literal\\*.');
  const types = nodes.map((n) => n.type);
  assert.ok(types.includes('bold'));
  assert.ok(types.includes('italic'));
  assert.ok(types.includes('bold_italic'));
  assert.ok(types.includes('strike'));
  assert.ok(types.includes('code'));
  const textCombined = nodes.filter((n) => n.type === 'text').map((n) => n.value).join('');
  assert.ok(textCombined.includes('*literal*'));
});

test('3. unordered, ordered, and nested lists', () => {
  const md = [
    '- **grow** (verb)',
    '  - transitive: grow corn',
    '- **cultivate**',
    '',
    '1. First step',
    '2. Second step',
  ].join('\n');
  const blocks = parseMarkdown(md);
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].type, 'list');
  assert.equal(blocks[0].ordered, false);
  assert.equal(blocks[0].items.length, 3);
  assert.ok(blocks[0].items[1].indent > blocks[0].items[0].indent);
  assert.equal(blocks[1].type, 'list');
  assert.equal(blocks[1].ordered, true);
  assert.equal(blocks[1].items.length, 2);
});

test('4. fenced code blocks preserve contents verbatim', () => {
  const md = '```text\n**not bold**\n- not a list\n```';
  const blocks = parseMarkdown(md);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'code_block');
  assert.equal(blocks[0].language, 'text');
  assert.equal(blocks[0].value, '**not bold**\n- not a list');
});

test('5. currency amounts are never parsed as inline math; real math is parsed', () => {
  const currency = parseInlineMarkdown('This costs $10 and that costs $25.');
  assert.ok(currency.every((n) => n.type === 'text'));

  const math = parseInlineMarkdown('Rate is $x^2 + 1$ per day.');
  const mathNode = math.find((n) => n.type === 'math');
  assert.ok(mathNode);
  assert.equal(mathNode.value, 'x^2 + 1');

  const blockMath = parseMarkdown('$$\na^2 + b^2 = c^2\n$$');
  assert.equal(blockMath[0].type, 'math_block');
  assert.ok(formatMathExpression('\\frac{1}{2} \\times x^2').includes('×'));
});

test('6. snake_case identifiers do not trigger italics', () => {
  const nodes = parseInlineMarkdown('Check word_dna_score and foo_bar_baz.');
  assert.ok(nodes.every((n) => n.type === 'text'));
});

test('7. streaming/truncated markdown stabilizes unclosed bold, code, and fences', () => {
  assert.equal(stabilizeStreamingMarkdown('**grow'), '**grow**');
  assert.equal(stabilizeStreamingMarkdown('Use `nav'), 'Use `nav`');
  assert.equal(stabilizeStreamingMarkdown('```js\nconst x = 1;'), '```js\nconst x = 1;\n```');
  assert.equal(stabilizeStreamingMarkdown('* bullet item'), '* bullet item');
  const parsed = parseMarkdown('## Key tip\n\nRemember **grow', { streaming: true });
  assert.equal(parsed[0].type, 'heading');
  assert.equal(parsed[1].type, 'paragraph');
  assert.ok(parsed[1].children.some((n) => n.type === 'bold'));
});

test('8. Raman screen renders assistant messages with MarkdownMessage (never raw tags or HTML)', () => {
  const raman = readFileSync(new URL('../app/raman.tsx', import.meta.url), 'utf8');
  assert.match(raman, /<MarkdownMessage/);
  assert.doesNotMatch(raman, /dangerouslySetInnerHTML|WebView/);
});
