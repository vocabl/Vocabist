// Phase 7: feature availability without provider credentials, speaking without Azure, the
// admin batch import and provider readiness screens. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { canRecord, speakingChoices } from '../src/utils/speaking.ts';
import { isUnavailable, UNAVAILABLE_TEXT } from '../src/utils/capabilities.ts';
import { batchLabel, importSummary, reviewQuery } from '../src/utils/adminReview.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('a feature is unavailable only when the server says so', () => {
  assert.equal(isUnavailable({ ai_coach: false }, 'ai_coach'), true);
  assert.equal(isUnavailable({ ai_coach: true }, 'ai_coach'), false);
  assert.equal(isUnavailable(undefined, 'ai_coach'), false);       // loading or offline: keep it usable
  assert.equal(isUnavailable({}, 'translation'), false);            // older server without the key
  assert.match(UNAVAILABLE_TEXT.speaking_assessment, /no score/);
});

test('sending for feedback is offered only when pronunciation can be assessed', () => {
  // canRecord is the older name of canAssess: it decides Send, not the local Record button
  assert.equal(canRecord({ available: true }), true);
  assert.equal(canRecord({ available: false }), false);
  assert.equal(canRecord(undefined), false);
});

test('speaking word choices: saved first, no duplicates, capped', () => {
  const saved = [{ id: 'a', headword: 'apple' }, { id: 'b', headword: 'bread', cefr: 'A1' }];
  const others = [{ id: 'b', headword: 'bread' }, { id: 'c', headword: 'cheap' }, { id: '', headword: 'x' }];
  assert.deepEqual(speakingChoices(saved, others).map((w) => w.id), ['a', 'b', 'c']);
  assert.equal(speakingChoices(saved, others, 2).length, 2);
  assert.deepEqual(speakingChoices(null, null), []);
});

test('speaking screen: picker without a word, local recording, no scores or upload without a provider', () => {
  const s = src('app/speaking/index.tsx');
  assert.match(s, /testID="speaking-pick"/);
  assert.match(s, /speakingChoices\(/);
  assert.match(s, /\{assessable \? \(\s*<Button label=\{state === 'done' \? 'Feedback received' : 'Send for pronunciation feedback'\}/);  // Send only when assessable
  assert.match(s, /if \(busy\.current \|\| !uri \|\| !assessable \|\| sentRef\.current\) return;/);
  // the permission request lives only in start(), which only the Record button calls
  assert.equal((s.match(/requestRecordingPermissionsAsync\(/g) || []).length, 1);
  assert.match(s, /no score is shown/);
});

test('Practice shows Learn From Anything without a disclosure', () => {
  const s = src('app/(tabs)/practice.tsx');
  assert.doesNotMatch(s, /showMore/);
  for (const id of ['learn-anything-card', 'visual-capture-card', 'read-learn-card', 'exams-card', 'mode-speaking']) {
    assert.match(s, new RegExp(`testID="${id}"`));
  }
});

test('word page and visual capture show honest unavailable states', () => {
  assert.match(src('app/word/[id].tsx'), /testID="ai-coach-unavailable"/);
  assert.match(src('app/visual-capture.tsx'), /testID="visual-unavailable"/);
});

test('admin: guard, provider readiness screen and batch import', () => {
  assert.match(src('app/admin/_layout.tsx'), /useIsAdmin\(\)/);
  assert.match(src('app/admin/_layout.tsx'), /<Redirect/);
  assert.match(src('app/admin/index.tsx'), /'\/admin\/providers'/);
  const p = src('app/admin/providers.tsx');
  assert.match(p, /Missing settings/);
  const r = src('app/admin/review.tsx');
  assert.match(r, /import-batch-\$\{b\.name\}/);
  assert.match(r, /review-type/);
  assert.match(r, /review-quality/);
});

test('review query and import messages', () => {
  assert.equal(reviewQuery({ entry_type: 'phrasal_verb', quality: 'AI_NOT_REVIEWED' }),
    'limit=50&entry_type=phrasal_verb&quality=AI_NOT_REVIEWED');
  assert.equal(batchLabel({ name: 'p7-words-b1', kind: 'words', count: 75, by_level: { B1: 75 } }), 'p7-words-b1 · 75 (B1 75)');
  assert.equal(importSummary({ created: ['a', 'b'], exists: ['c'], rejected: [] }),
    '2 added for review, 1 already present. Nothing was published.');
  assert.equal(importSummary({ added: [], skipped: ['x'] }), '0 added for review, 1 skipped. Nothing was published.');
});
