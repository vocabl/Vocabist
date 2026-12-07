// Learning helpers (src/utils/learning.ts) and their screen wiring. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { feedbackSections, sourceLabel, tryAgainKeepsText } from '../src/utils/learning.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

const FB = {
  your_sentence: 'She are resilient.',
  did_well: { text: 'Good use of the word.', source: 'ai' },
  improvement: { text: 'Start with a capital letter.', source: 'verified' },
  natural_version: { text: 'She is resilient.', source: 'ai' },
  why: null,
  try_again: { prompt: 'Rewrite your sentence with the improvement, in your own words.' },
};

test('feedback sections follow the teacher order and skip empty parts', () => {
  const s = feedbackSections(FB);
  assert.deepEqual(s.map((x) => x.title), ['Your sentence', 'What you did well', 'One improvement', 'A more natural version']);
  assert.equal(s[0].source, 'you');
  assert.deepEqual(feedbackSections(null), []);
});

test('every AI part is labelled as a suggestion, verified parts as checked', () => {
  assert.equal(sourceLabel('ai'), 'AI suggestion, may be wrong');
  assert.equal(sourceLabel('verified'), 'Checked by Vocabist');
  assert.equal(sourceLabel('you'), null);
});

test('try again keeps the sentence only when there is something to fix', () => {
  assert.equal(tryAgainKeepsText(FB), true);
  assert.equal(tryAgainKeepsText({ ...FB, improvement: null, natural_version: null }), false);
});

test('UseItPanel renders the structured feedback and a try-again action', () => {
  const panel = src('src/components/UseItPanel.tsx');
  assert.match(panel, /feedbackSections\(fb\.feedback\)/);
  assert.match(panel, /testID="use-it-try-again"/);
  assert.match(panel, /AI opinion/);
});

import { memoryInsightLines, readingLine, reviewMeta, skillRows } from '../src/utils/learning.ts';

test('Smart Review card shows count, time estimate and overdue; older APIs still work', () => {
  assert.equal(reviewMeta({ due: 5, overdue: 2, maintenance_today: 1, estimated_minutes: 5 }),
    '5 due · about 5 min · 2 overdue · 1 mastered check');
  assert.equal(reviewMeta({ due: 3, overdue: 0 }), '3 due');
  assert.equal(reviewMeta({ due: 0, overdue: 0 }), 'Nothing due right now');
  assert.equal(reviewMeta({ due: 0, overdue: 0, forget_soon: 2 }), 'Nothing due now · 2 coming up in the next few days');
});

test('memory insight lines skip zero counts and keep word links', () => {
  const mi = {
    is_estimate: true, note: 'n', due: 1, estimated_minutes: 1,
    needs_attention: { count: 1, words: [{ word_id: 'w', headword: 'wander' }] },
    recently_mastered: { count: 0, words: [] }, maintained: { count: 3 },
    forget_soon: { count: 2, words: [], days: 3 },
  };
  const lines = memoryInsightLines(mi);
  assert.deepEqual(lines.map((l) => l.key), ['attention', 'forget_soon', 'maintained']);
  assert.match(lines[0].text, /^1 word needs attention/);
  assert.equal(lines[0].words[0].headword, 'wander');
  assert.match(lines[1].text, /^2 words are likely to need a review in the next 3 days/);
  assert.deepEqual(memoryInsightLines(undefined), []);
});

test('skill rows hide listening until it was practised; reading line only when something was read', () => {
  const r = (answered) => ({ answered, correct: answered, accuracy: answered >= 5 ? 100 : null });
  const s = { recognition: r(6), recall: r(2), context: r(0), listening: r(0) };
  assert.deepEqual(skillRows(s).map((x) => x.key), ['recognition', 'recall', 'context']);
  assert.equal(skillRows({ ...s, listening: r(1) }).length, 4);
  assert.deepEqual(skillRows(null), []);
  assert.equal(readingLine({ articles: 2, checks: 3, comprehension: 71 }),
    '2 articles read in the last 30 days · 71% of comprehension questions right');
  assert.equal(readingLine({ articles: 0, checks: 0, comprehension: null }), null);
});

test('Practice and Progress screens use the shared helpers', () => {
  assert.match(src('app/(tabs)/practice.tsx'), /import \{ reviewMeta, type ReviewCounts \} from '@\/src\/utils\/learning'/);
  const prog = src('app/progress.tsx');
  for (const id of ['progress-skills', 'progress-reading', 'progress-memory-insights']) assert.ok(prog.includes(id), id);
});

import { naturalUse } from '../src/utils/learning.ts';

test('use-it-naturally shows only stored fields and hides when there are none', () => {
  assert.equal(naturalUse({ headword: 'abate' }), null);
  assert.equal(naturalUse({ headword: 'abate', collocations: [], grammar_patterns: null, register: 'slangy' }), null);
  const n = naturalUse({ headword: 'abate', collocations: ['the storm abated', 'abate the noise', 'abate the noise', ' '],
    grammar_patterns: ['abate something'], register: 'formal' });
  assert.deepEqual(n.collocations, ['the storm abated', 'abate the noise']);
  assert.deepEqual(n.patterns, ['abate something']);
  assert.equal(n.register.label, 'Formal');
  assert.equal(n.canPractiseCollocation, true);                       // "abate the noise" has the exact word
  assert.equal(naturalUse({ headword: 'abate', collocations: ['the storm abated'] }).canPractiseCollocation, false);
});

test('word screen renders the section from naturalUse', () => {
  const screen = src('app/word/[id].tsx');
  assert.match(screen, /const natural = naturalUse\(w\)/);
  assert.match(screen, /testID="section-natural"/);
  assert.match(screen, /mode=collocation/);
});

import { answersReady, checkSummary } from '../src/utils/learning.ts';

test('reading check needs every answer and summarises honestly', () => {
  const qs = [{ question: 'a', options: ['x', 'y'] }, { question: 'b', options: ['x', 'y'] }];
  assert.equal(answersReady(qs, { 0: 1 }), null);
  assert.deepEqual(answersReady(qs, { 0: 1, 1: 0 }), [1, 0]);
  assert.equal(answersReady([], {}), null);
  assert.match(checkSummary({ results: [], correct: 3, total: 3 }), /^All 3 right/);
  assert.match(checkSummary({ results: [], correct: 1, total: 3 }), /^1 of 3 right/);
  const reader = src('app/read/[id].tsx');
  for (const id of ['reader-questions', 'reader-check', 'reader-vocabulary', 'reader-expressions']) assert.ok(reader.includes(id), id);
  assert.match(reader, /\/articles\/\$\{id\}\/check/);
});

import { pickedForYou, withoutIds } from '../src/utils/learning.ts';

test('discover shows personal picks with reasons and does not repeat them', () => {
  const s = [
    { id: 'a', headword: 'a', source: 'connected', reason: 'The opposite of “b”, which you practised' },
    { id: 'c', headword: 'c', source: 'reading', reason: 'From “X”, which you read' },
    { id: 'd', headword: 'd', source: 'level', reason: 'New at your level (B1)' },
  ];
  assert.deepEqual(pickedForYou(s).map((x) => x.id), ['a', 'c']);
  assert.deepEqual(pickedForYou(undefined), []);
  assert.deepEqual(withoutIds([{ id: 'a' }, { id: 'd' }], pickedForYou(s)).map((x) => x.id), ['d']);
  const screen = src('app/(tabs)/discover.tsx');
  assert.match(screen, /testID=\{`picked-reason-\$\{w\.id\}`\}/);
});

import {
  blockingAfterReview, editChanges, gateCodes, parseList, qualityText, reviewQuery,
} from '../src/utils/adminReview.ts';

test('admin review: filters, codes and the reviewed tick', () => {
  assert.equal(reviewQuery({ search: ' calm ', cefr: 'B1', part_of_speech: '' }), 'limit=50&search=calm&cefr=B1');
  assert.equal(qualityText('AI_NOT_REVIEWED'), 'AI-written: a person must check it');
  assert.equal(qualityText('SOMETHING_NEW'), 'something new');
  // ticking "reviewed" clears only the AI flag, never another blocking check
  assert.deepEqual(blockingAfterReview(['AI_NOT_REVIEWED', 'SELF_SYNONYM'], true), ['SELF_SYNONYM']);
  assert.deepEqual(blockingAfterReview(['AI_NOT_REVIEWED'], false), ['AI_NOT_REVIEWED']);
  assert.deepEqual(gateCodes({ readiness: { blocking: [{ code: 'SELF_SYNONYM' }] }, validation: { errors: [{ code: 'X' }] } }),
    ['SELF_SYNONYM', 'X']);
  assert.deepEqual(gateCodes('plain'), []);
});

test('admin edit sends only changed fields', () => {
  const w = { simple_definition: 'calm', example: 'Stay calm.', collocations: ['stay calm'], grammar_patterns: [], register: null };
  const same = { simple_definition: 'calm', example: 'Stay calm.', collocations: 'stay calm', grammar_patterns: '', register: '' };
  assert.deepEqual(editChanges(w, same), {});
  assert.deepEqual(editChanges(w, { ...same, collocations: 'stay calm\nkeep calm, keep calm', register: 'neutral' }),
    { collocations: ['stay calm', 'keep calm'], register: 'neutral' });
  assert.deepEqual(parseList(' a ,\n\nb,a'), ['a', 'b']);
  const screen = src('app/admin/review.tsx');
  assert.match(screen, /publishReviewed\(w\.id, isReviewed\)/);
  assert.match(screen, /disabled=\{!!busy \|\| blocking\.length > 0/);
});

import { pickRecording } from '../src/utils/pronunciation.ts';

test('pronunciation: unknown-accent recordings play but are never behind a US/UK label', () => {
  assert.equal(pickRecording({ us_url: 'u', uk_url: 'k', url: 'x' }, 'uk'), 'k');
  assert.equal(pickRecording({ us_url: null, uk_url: null, url: 'x' }, 'us'), 'x');
  assert.equal(pickRecording({ us_url: 'u' }, 'uk'), 'u');
  assert.equal(pickRecording(null, 'us'), null);
  const controls = src('src/components/word/PronunciationControls.tsx');
  assert.match(controls, /\{audio\?\.us_url \? \(/);
  assert.match(controls, /\{audio\?\.uk_url \? \(/);
  assert.doesNotMatch(controls, /audio\?\.url \?/);
  assert.match(src('src/utils/audio.ts'), /const recorded = pickRecording\(a, accent\)/);
});
