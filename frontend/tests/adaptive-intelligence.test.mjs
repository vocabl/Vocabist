import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');

test('progress.tsx renders Adaptive Learning dashboard with empty state and actionable links', () => {
  const src = fs.readFileSync(path.join(root, 'app/progress.tsx'), 'utf8');
  assert.match(src, /testID="progress-adaptive"/);
  assert.match(src, /testID="progress-adaptive-empty"/);
  assert.match(src, /testID="progress-adaptive-skills"/);
  assert.match(src, /testID="progress-adaptive-confusions"/);
  assert.match(src, /testID="progress-adaptive-recs"/);
  assert.match(src, /FSRS-6 schedules reviews/);
  assert.match(src, /go\(p\.href\)/);
  assert.match(src, /rec\.href && go\(rec\.href\)/);
});
