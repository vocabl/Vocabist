// Phase 7.1: NVIDIA pre-review screen (advice only), and wiring. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  attentionChecks, countsLine, outcomeText, outcomeTone, runSummary, splitSubject,
} from '../src/utils/prereview.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('outcomes are described plainly and toned', () => {
  assert.match(outcomeText('ready_for_human_review'), /your review/);
  assert.equal(outcomeText('something_new'), 'something new');
  assert.equal(outcomeTone('needs_correction'), 'warn');
  assert.equal(outcomeTone('ready_for_human_review'), 'brand');
  assert.equal(outcomeTone('uncertain'), 'neutral');
});

test('failures first, then uncertain; passes hidden', () => {
  const c = [{ code: 'a', label: 'A', status: 'pass' }, { code: 'b', label: 'B', status: 'uncertain' },
    { code: 'c', label: 'C', status: 'fail' }, { code: 'd', label: 'D', status: 'not_applicable' }];
  assert.deepEqual(attentionChecks(c).map((x) => x.code), ['c', 'b']);
  assert.deepEqual(attentionChecks(null), []);
});

test('subjects, counts and run messages', () => {
  assert.deepEqual(splitSubject('word:put-off'), { kind: 'word', id: 'put-off' });
  assert.deepEqual(splitSubject('scenario:a:b'), { kind: 'scenario', id: 'a:b' });
  assert.equal(countsLine({}), 'No pre-reviews yet');
  assert.equal(countsLine({ ready_for_human_review: 2, needs_correction: 1 }), '1 needs correction · 2 no problems found');
  const m = runSummary({ reviewed: [1, 2], failed: [{ reason: 'rate_limited' }], remaining: 4, stopped: 'provider_failures' });
  assert.match(m, /2 pre-reviewed, 1 failed \(rate_limited\), 4 left/);
  assert.match(m, /Nothing was approved or published\./);
});

test('the pre-review screen never offers publishing and says review is still needed', () => {
  const s = src('app/admin/prereview.tsx');
  assert.doesNotMatch(s, /publish(Reviewed|Scenario|Comparison)?\(/);
  assert.doesNotMatch(s, /reviewed: true/);
  assert.match(s, /never approves or publishes/);
  assert.match(s, /prereviewAccept\(/);
  assert.match(s, /d\.status === 'REVIEW'/);                       // accept only while in review
  assert.match(src('app/admin/index.tsx'), /'\/admin\/prereview'/);
  assert.match(src('app/admin/review.tsx'), /prereview-open-/);
});

test('the admin API client sends pre-review runs with a long timeout and no publish flag', () => {
  const s = src('src/api/admin.ts');
  assert.match(s, /'\/admin\/prereview\/run', \{ method: 'POST', body: \{ kind, \.\.\.opts \}, timeoutMs: 280000 \}/);
  assert.match(s, /content_hash: contentHash/);
});
