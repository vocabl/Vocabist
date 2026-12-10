// Admin AI vocabulary generation jobs: progress, stop reasons, actions. Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { canCancel, canResume, formatJobTime, jobProgress, stopReasonText } from '../src/utils/generationJob.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('progress counts only new unique words and reads "47 / 500 unique words generated"', () => {
  const p = jobProgress({ status: 'PARTIAL', requested_count: 500, valid_count: 47, generated_count: 201, duplicate_count: 154 });
  assert.equal(p.label, '47 / 500 unique words generated');
  assert.equal(p.remaining, 453);
  assert.equal(p.percent, 9);
});

test('a job that did not complete never shows 100%', () => {
  assert.equal(jobProgress({ status: 'PARTIAL', requested_count: 100, valid_count: 100 }).percent, 99);
  assert.equal(jobProgress({ status: 'RUNNING', requested_count: 1000, valid_count: 999 }).percent, 99);
  assert.equal(jobProgress({ status: 'COMPLETED', requested_count: 100, valid_count: 100 }).percent, 100);
  assert.equal(jobProgress({ status: 'FAILED', requested_count: 0, valid_count: 0 }).percent, 0);
  // generated > requested (job 2 in the incident: 124 generated for 100) is not progress
  assert.equal(jobProgress({ status: 'PARTIAL', requested_count: 100, valid_count: 14, generated_count: 124 }).done, 14);
});

test('stop reasons: server sentence first, then a known code, then the raw code', () => {
  assert.equal(stopReasonText({ stop_reason: 'saturated', stop_detail: 'Custom sentence.' }), 'Custom sentence.');
  assert.match(stopReasonText({ stop_reason: 'saturated' }), /already exist/);
  assert.match(stopReasonText({ stop_reason: 'interrupted' }), /restarted/);
  assert.equal(stopReasonText({ stop_reason: 'something_new' }), 'something_new');
  assert.equal(stopReasonText({}), null);
});

test('resume and cancel are offered only when safe', () => {
  assert.equal(canResume({ status: 'PARTIAL', requested_count: 10, valid_count: 4 }), true);
  assert.equal(canResume({ status: 'FAILED', requested_count: 10, valid_count: 0 }), true);
  assert.equal(canResume({ status: 'COMPLETED', requested_count: 10, valid_count: 10 }), false);
  assert.equal(canResume({ status: 'CANCELLED', requested_count: 10, valid_count: 2 }), false);
  assert.equal(canResume({ status: 'PARTIAL', requested_count: 10, valid_count: 4, resumable: false }), false);
  assert.equal(canCancel({ status: 'RUNNING' }), true);
  assert.equal(canCancel({ status: 'QUEUED' }), true);
  assert.equal(canCancel({ status: 'PARTIAL' }), false);
});

test('timestamps render in UTC or as a dash', () => {
  assert.equal(formatJobTime('2026-12-06T14:03:59.123+00:00'), '2026-12-06 14:03');
  assert.equal(formatJobTime(null), '-');
  assert.equal(formatJobTime('garbage'), '-');
});

test('jobs screen shows progress, remaining, batches, reason, timestamps and resume', () => {
  const s = src('app/admin/jobs.tsx');
  for (const needle of ['jobProgress(j)', 'remaining', 'label="batches"', 'stopReasonText(j)', 'formatJobTime(j.started_at)',
    'formatJobTime(j.completed_at)', 'adminApi.resumeJob', 'canResume(j)', 'fallback used', 'Last error', 'REVIEW']) {
    assert.ok(s.includes(needle), `jobs.tsx should contain ${needle}`);
  }
  assert.match(src('src/api/admin.ts'), /resumeJob: \(id: string\) => api<Job>\(`\/admin\/ai\/jobs\/\$\{id\}\/resume`/);
});
