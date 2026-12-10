// Admin AI screens: chain editing, validation that mirrors the server, token limits and honest display text.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  MAX_CHAIN_LENGTH, addToChain, benchmarkLine, chainProblems, eligibleModels, lifecycleLabel, lifecycleTone, metricName,
  moveInChain, msText, parseDailyTokens, policyText, reliabilityText, removeFromChain, sameChain,
} from '../src/utils/aiAdmin.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

const M = (key, caps, extra = {}) => ({ key, display_name: key.toUpperCase(), capabilities: caps, routable: true, ...extra });
const MODELS = [
  M('bolt', ['chat']), M('svl', ['chat', 'vision']), M('lightning', ['chat']), M('embed', ['embedding']),
  M('old', ['chat'], { retired: 'HTTP 410' }), M('embed8b', ['embedding'], { routing_blockers: ['4096 dimensions'] }),
  M('ultra', ['chat'], { lifecycle: 'experimental' }),
];

test('moving, removing and adding keep the chain a plain ordered list and never mutate the input', () => {
  const c = ['a', 'b', 'c'];
  assert.deepEqual(moveInChain(c, 2, -1), ['a', 'c', 'b']);
  assert.deepEqual(moveInChain(c, 0, -1), ['a', 'b', 'c']);     // off the top: unchanged
  assert.deepEqual(moveInChain(c, 2, 1), ['a', 'b', 'c']);      // off the bottom: unchanged
  assert.deepEqual(moveInChain(c, 5, 1), ['a', 'b', 'c']);
  assert.deepEqual(removeFromChain(c, 1), ['a', 'c']);
  assert.deepEqual(addToChain(c, 'd'), ['a', 'b', 'c', 'd']);
  assert.deepEqual(addToChain(c, 'a'), c);                      // no duplicates
  assert.deepEqual(c, ['a', 'b', 'c']);
  assert.equal(addToChain(['1', '2', '3', '4', '5', '6'], '7').length, MAX_CHAIN_LENGTH);
  assert.ok(sameChain(['a', 'b'], ['a', 'b']) && !sameChain(['a', 'b'], ['b', 'a']) && !sameChain(['a'], ['a', 'b']));
});

test('only capable, live, routable models that are not already in the chain can be added', () => {
  const keys = eligibleModels('chat', MODELS, ['bolt']).map((m) => m.key);
  assert.deepEqual(keys, ['svl', 'lightning', 'ultra']);        // not retired, not embedding, not 'bolt'
  assert.deepEqual(eligibleModels('embedding', MODELS, []).map((m) => m.key), ['embed']);   // 8B is blocked
});

test('chain validation gives the same reasons the server gives', () => {
  assert.deepEqual(chainProblems('classification', 'chat', ['bolt', 'svl'], MODELS), []);
  assert.match(chainProblems('classification', 'chat', [], MODELS)[0], /empty/);
  assert.match(chainProblems('classification', 'chat', ['bolt', 'bolt'], MODELS).join(' '), /more than once/);
  assert.match(chainProblems('classification', 'chat', ['old'], MODELS).join(' '), /retired/);
  assert.match(chainProblems('classification', 'chat', ['embed'], MODELS).join(' '), /lacks the "chat" capability/);
  assert.match(chainProblems('semantic_embedding', 'embedding', ['embed8b'], MODELS).join(' '), /4096 dimensions/);
  assert.match(chainProblems('classification', 'chat', ['nope'], MODELS).join(' '), /not a registered model/);
  assert.match(chainProblems('classification', 'chat', ['a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7'], MODELS).join(' '), /At most 6/);
  assert.match(chainProblems('semantic_embedding', 'embedding', ['embed', 'embed'], MODELS).join(' '), /exactly one/);
});

test('daily token limits: digits only, 0 removes the limit, an absurd value is refused', () => {
  assert.deepEqual(parseDailyTokens('250000'), { ok: true, value: 250000 });
  assert.deepEqual(parseDailyTokens(' 250,000 '), { ok: true, value: 250000 });
  assert.deepEqual(parseDailyTokens('0'), { ok: true, value: 0 });
  for (const bad of ['', '  ', '-5', '1.5', 'abc', '10e3', '99999999999', '9'.repeat(30)]) {
    const r = parseDailyTokens(bad);
    assert.equal(r.ok, false, bad);
    assert.ok(r.error.length > 5);
  }
  assert.equal(parseDailyTokens(undefined).ok, false);
});

test('labels never present an unmeasured model as measured', () => {
  assert.equal(benchmarkLine(null), 'Not measured');
  assert.equal(benchmarkLine(undefined), 'Not measured');
  assert.equal(benchmarkLine({ metric: 'x', value: null, scale: '0-100', basis: 'b' }), 'Not measured');
  const h = { metric: 'vocabulary_generation_score', value: 88.6, scale: '0-100', basis: '30 samples, stage2' };
  assert.equal(benchmarkLine(h, '2026-12-10'), '88.6 Vocabulary generation score (30 samples, stage2), 10 Dec 2026');
  assert.equal(benchmarkLine(h), '88.6 Vocabulary generation score (30 samples, stage2)');
  assert.equal(metricName('retrieval_mrr'), 'Retrieval mrr');
  assert.equal(msText(8303.4), '8,303 ms');
  assert.equal(msText(null), '—');
  assert.equal(msText(Number.NaN), '—');
  assert.equal(reliabilityText(null), '—');
  assert.equal(reliabilityText({ http_calls: 72, http_ok: 72, valid_output: 26, valid_output_of: 30 }),
    '100.0% of 72 calls answered; 26 of 30 valid outputs');
  assert.equal(reliabilityText({ valid_output: 12, valid_output_of: 12 }), '12 of 12 valid outputs');
  assert.equal(reliabilityText({}), '—');
  assert.equal(lifecycleLabel('experimental'), 'Experimental');
  assert.equal(lifecycleLabel(undefined), 'Unknown');
  assert.equal(lifecycleTone('active'), 'brand');
  assert.equal(lifecycleTone('experimental'), 'warn');
  assert.equal(lifecycleTone('retired'), 'neutral');
  assert.equal(policyText({ retries: null, fallback: true, output_validation: 'language_checked', backoff_max_s: 8 }),
    'Falls back; default retries, backoff capped at 8 s; output check: language checked');
  assert.equal(policyText(undefined), '—');
});

test('the admin AI screens call only the documented endpoints and keep credentials out of the bundle', () => {
  const api = src('src/api/admin.ts');
  for (const p of ['/admin/ai/benchmark', '/admin/ai/health', '/admin/ai/budgets', '/admin/ai/routing']) assert.ok(api.includes(p), p);
  const screens = ['app/admin/models.tsx', 'app/admin/routing.tsx', 'app/admin/usage.tsx', 'app/admin/providers.tsx', 'app/admin/benchmark.tsx']
    .map(src).join('\n');
  assert.ok(!/NVIDIA_API_KEY|nvapi-|Authorization/i.test(screens + api.replace(/Authorization/g, '')), 'no credential in the AI admin code');
  assert.ok(src('app/admin/_layout.tsx').includes('useIsAdmin'), 'every admin screen sits behind the admin guard');
  assert.ok(src('app/admin/index.tsx').includes('/admin/benchmark'), 'the benchmark screen is reachable from the control center');
});

test('the routing editor asks before saving and shows the server\'s refusal instead of hiding it', () => {
  const r = src('app/admin/routing.tsx');
  assert.ok(r.includes('Alert.alert'), 'a change is confirmed');
  assert.ok(r.includes('chainProblems'), 'client-side check mirrors the server');
  assert.ok(/catch \(e\)/.test(r) && r.includes('setError'), 'a server error is shown to the admin');
});
