import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');

test('progress.tsx renders 7-day forecast and M1.0 milestones/achievements', () => {
  const src = fs.readFileSync(path.join(root, 'app/progress.tsx'), 'utf8');
  assert.match(src, /testID="progress-memory-forecast"/);
  assert.match(src, /testID="progress-achievements"/);
  assert.match(src, /testID=\{`achievement-\$\{a\.key\}`\}/);
  assert.match(src, /o\.xp != null/);
  assert.match(src, /o\.achievements && o\.achievements\.length > 0/);
  assert.match(src, /testID="progress-mastery-stages"/);
});

test('word/[id].tsx renders M1.0 Word DNA completeness, provenance, and 8-stage path', () => {
  const src = fs.readFileSync(path.join(root, 'app/word/[id].tsx'), 'utf8');
  assert.match(src, /testID="word-dna-summary"/);
  assert.match(src, /d\.word_dna\.completeness\.populated/);
  assert.match(src, /d\.word_dna\.completeness\.total/);
  assert.match(src, /d\.word_dna\.provenance\.source/);
  assert.match(src, /d\.word_dna\.completeness\.score/);
  assert.match(src, /testID="word-dna-etymology-status"/);
  assert.match(src, /testID="word-learning-path"/);
});
