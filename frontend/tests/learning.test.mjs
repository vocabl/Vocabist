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
