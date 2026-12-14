// Admin AI vocabulary generation jobs: progress, stop reasons, actions. Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { canCancel, canResume, formatJobTime, jobProgress, jobStateText, modelCallLines, stopReasonText, tokenSummary } from '../src/utils/generationJob.ts';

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

test('PR #13 job payloads: server sentences win, new fields are harmless, resume offers the remaining target', () => {
  // Sentences as the backend writes them (vocab_generation.py; the hard limit as recorded in validation run 49249690827).
  const hard = 'Stopped at the hard candidate limit of this run: 200 candidate words (200 allowed = 25x the 141 needed, '
    + 'at most 200) with 16 words still to generate; most candidates were duplicates or rejected. Resume to continue.';
  const partial = { status: 'PARTIAL', requested_count: 141, valid_count: 125, stop_reason: 'candidate_budget_exhausted',
    stop_detail: hard, resumable: true, excluded_models: { 'nemotron-lightning': 'bad_request' } };
  assert.equal(stopReasonText(partial), hard);
  assert.equal(canResume(partial), true);
  assert.equal(jobProgress(partial).remaining, 16);
  assert.equal(jobStateText(partial), 'Partial');

  const config = { status: 'FAILED', requested_count: 50, valid_count: 0, stop_reason: 'provider_configuration',
    stop_detail: 'The AI provider rejected the request or is not configured (auth_failed); retrying would not help.' };
  assert.match(stopReasonText(config), /auth_failed/);
  assert.match(stopReasonText({ stop_reason: 'provider_configuration' }), /.+/);

  const skipped = { status: 'PARTIAL', requested_count: 100, valid_count: 40, stop_reason: 'provider_unavailable',
    stop_detail: 'Every model of the route was skipped in this run (inkling-2-mini: bad_request). '
      + 'Resume later: a resumed run tries every model again.', resumable: true };
  assert.match(stopReasonText(skipped), /Resume later/);
  assert.equal(canResume(skipped), true);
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

test('token summary counts failed and estimated calls; empty usage shows nothing', () => {
  assert.equal(tokenSummary({ total: 12400, failed_calls_total: 1300, estimated_total: 800 }),
    '12,400 tokens (1,300 in failed calls, 800 estimated)');
  assert.equal(tokenSummary({ total: 900 }), '900 tokens');
  assert.equal(tokenSummary({ total: 0 }), null);
  assert.equal(tokenSummary(undefined), null);
});

test('model calls list every model used, failures included, most used first', () => {
  assert.deepEqual(modelCallLines({
    'nemotron-super-vl': { calls: 3, failures: 0, tokens: 9000 },
    'nemotron-lightning': { calls: 5, failures: 2, tokens: 12000 },
    'nemotron-bolt': { calls: 1, failures: 1, tokens: 0 },
  }), ['nemotron-lightning 5 calls (2 failed)', 'nemotron-super-vl 3 calls', 'nemotron-bolt 1 call (1 failed)']);
  assert.deepEqual(modelCallLines(undefined), []);
});

test('job state says when a running job lost its worker', () => {
  assert.equal(jobStateText({ status: 'RUNNING', lease_expired: true }), 'Running: worker stopped, waiting for recovery');
  assert.equal(jobStateText({ status: 'RUNNING', lease_expired: false }), 'Running');
  assert.equal(jobStateText({ status: 'QUEUED' }), 'Queued');
  assert.equal(jobStateText({ status: 'PARTIAL' }), 'Partial');
  assert.match(stopReasonText({ stop_reason: 'token_budget_exhausted' }), /token budget/);
});

test('jobs screen shows store durability, legacy import, retries, tokens and model calls', () => {
  const s = src('app/admin/jobs.tsx');
  for (const needle of ['job-store-warning', 'importLegacyJobs(false)', 'label="retries"', 'tokenSummary(j.tokens)',
    'modelCallLines(j.model_calls)', 'jobStateText(j)', 'Token budget']) {
    assert.ok(s.includes(needle), `jobs.tsx should contain ${needle}`);
  }
  assert.match(src('src/api/admin.ts'), /importLegacyJobs: \(dryRun: boolean\)/);
});
