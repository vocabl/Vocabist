// Admin AI screens: chain editing, validation that mirrors the server, token limits and honest display text.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  MAX_CHAIN_LENGTH, addToChain, benchmarkLine, chainProblems, eligibleModels, lifecycleLabel, lifecycleTone, metricName,
  MONITOR_INTERVALS, healthLabel, healthTone, intervalText, isProblem, nextInterval, normaliseHealth,
  moveInChain, msText, parseDailyTokens, policyText, reliabilityText, removeFromChain, sameChain,
  availabilityLabel, budgetChangeCheck, budgetSourceLabel, budgetUsePercent, diagnosisFacts, resetText, schedulerText,
  splitRetired, stateErrorText, tokensText,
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
  const screens = ['app/admin/models.tsx', 'app/admin/routing.tsx', 'app/admin/usage.tsx', 'app/admin/providers.tsx', 'app/admin/benchmark.tsx',
    'app/admin/budgets.tsx', 'app/admin/health.tsx']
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

test('model health statuses map to a tone and label whatever their letter case', () => {
  assert.equal(normaliseHealth(' rate-limited '), 'RATE_LIMITED');
  assert.equal(normaliseHealth(undefined), 'UNKNOWN');
  assert.equal(healthTone('AVAILABLE'), 'ok');
  assert.equal(healthTone('available'), 'ok');
  assert.equal(healthTone('DEGRADED'), 'warn');
  assert.equal(healthTone('RATE_LIMITED'), 'warn');
  for (const s of ['UNAVAILABLE', 'AUTH_ERROR', 'CONFIGURATION_ERROR']) { assert.equal(healthTone(s), 'bad'); assert.ok(isProblem(s)); }
  assert.equal(healthTone('UNKNOWN'), 'neutral');
  assert.ok(!isProblem('DEGRADED'));
  assert.equal(healthLabel('AUTH_ERROR'), 'Auth error');
  assert.equal(healthLabel('something_new'), 'Something new');
  assert.deepEqual([...MONITOR_INTERVALS], [30, 60, 300]);
  assert.equal(intervalText(30), '30 s');
  assert.equal(intervalText(300), '5 min');
  assert.equal(nextInterval(30), 60);
  assert.equal(nextInterval(300), 30);
  assert.equal(nextInterval(45), 60);
});

test('the mobile health screen goes through the backend for checks and changes, and is reachable', () => {
  const api = src('src/api/admin.ts');
  for (const p of ['/admin/ai/monitor', '/admin/ai/monitor/settings']) assert.ok(api.includes(p), p);
  const screen = src('app/admin/health.tsx');
  assert.ok(screen.includes('monitorCheck') && screen.includes('monitorSetModel') && screen.includes('monitorSetGlobal'));
  assert.ok(/catch \(e\)/.test(screen) && screen.includes('setError'), 'a refused change is shown');
  assert.ok(!/NVIDIA_API_KEY|nvapi-/i.test(screen), 'no credential in the screen');
  assert.ok(src('app/admin/index.tsx').includes('/admin/health'), 'reachable from the control center');
});

test('settings writes send the version the admin saw and a 409 is shown, not hidden (H-1)', () => {
  const api = src('src/api/admin.ts');
  assert.ok(api.includes('expected_version: expectedVersion'));
  assert.ok(src('app/admin/routing.tsx').includes('adminApi.setRouting(r.task, chain, enabled, r.version)'));
  assert.ok(src('app/admin/budgets.tsx').includes('adminApi.setBudget(b.task, value, b.version ?? 0)'), 'a budget save sends the version shown');
  assert.ok(/catch \(e\)/.test(src('app/admin/routing.tsx')) && src('app/admin/routing.tsx').includes('setError'));
});

// ---- AI Budgets, diagnostics, retired models, Auto-Pinger ------------------------------------------------------
const B = (over = {}) => ({ task: 'classification', daily_limit: 1000, used_today: 300, reserved_now: 200, remaining: 500,
  exhausted: false, source: 'admin', open_reservations: 2, version: 3, editable: true, ...over });

test('AI Budgets is its own menu entry and screen, behind the admin guard', () => {
  const nav = src('app/admin/index.tsx');
  assert.ok(nav.includes("href: '/admin/budgets'") && nav.includes("title: 'AI Budgets'"));
  const screen = src('app/admin/budgets.tsx');
  for (const f of ['daily_limit', 'used_today', 'reserved_now', 'remaining', 'open_reservations', 'version', 'resets_at', 'shared', 'budgetSourceLabel'])
    assert.ok(screen.includes(f), f);
  assert.ok(screen.includes('Alert.alert'), 'a change is confirmed first');
  assert.ok(/e\.status === 409/.test(screen) && screen.includes('q.refetch()'), 'a 409 reloads the current value');
  assert.ok(!/useState<.*budgets|setQueryData/.test(screen), 'no local-only budget state is ever presented as saved');
  assert.ok(src('app/admin/usage.tsx').includes("'/admin/budgets'"), 'AI Usage links to AI Budgets instead of a second editor');
  assert.ok(!src('app/admin/usage.tsx').includes('setBudget'), 'one budget editor only');
});

test('budget helpers: source, usage, reset time and a confirmed, validated change', () => {
  assert.equal(budgetSourceLabel('admin'), 'Set by an admin');
  assert.equal(budgetSourceLabel('environment'), 'Server environment');
  assert.equal(budgetSourceLabel('default'), 'Built-in default');
  assert.equal(budgetSourceLabel(null), 'No limit');
  assert.equal(budgetUsePercent(B()), 50);
  assert.equal(budgetUsePercent(B({ daily_limit: null })), null);
  assert.equal(budgetUsePercent(B({ used_today: 5000 })), 100);
  assert.equal(tokensText(1234567), '1,234,567');
  assert.equal(resetText('2026-12-13T00:00:00+00:00', new Date('2026-12-12T18:48:00Z')), 'Resets in 5 h 12 min (00:00 UTC)');
  // without the server's resets_at the next UTC midnight is computed; an invalid clock gives the fixed text
  assert.equal(resetText(undefined, new Date('2026-12-12T18:48:00Z')), 'Resets in 5 h 12 min (00:00 UTC)');
  assert.equal(resetText(undefined, new Date('invalid')), 'Resets at 00:00 UTC');
  const ok = budgetChangeCheck(B(), '2000');
  assert.ok(ok.ok && ok.value === 2000 && /1,000 tokens → 2,000 tokens/.test(ok.summary) && !ok.warning);
  const low = budgetChangeCheck(B(), '400');
  assert.ok(low.ok && /already used or reserved/.test(low.warning));
  assert.ok(budgetChangeCheck(B(), '0').ok);
  assert.equal(budgetChangeCheck(B(), '1000').ok, false);
  assert.equal(budgetChangeCheck(B(), 'lots').ok, false);
  assert.equal(budgetChangeCheck(B({ editable: false }), '5').ok, false);
});

test('409 and 503 answers are explained, never shown as a generic failure', () => {
  assert.match(stateErrorText(409, 'x', { code: 'ai_state_conflict' }), /changed this meanwhile/);
  assert.match(stateErrorText(503, 'x', { code: 'ai_state_unavailable' }), /unavailable right now.*nothing was saved/);
  assert.match(stateErrorText(0, ''), /No connection/);
  assert.match(stateErrorText(401, ''), /Sign in again/);
  assert.match(stateErrorText(403, ''), /not an admin/);
  assert.equal(stateErrorText(400, 'Unknown task'), 'Unknown task');
});

test('model diagnosis keeps enabled, configured, available, healthy and retired apart', () => {
  const d = { enabled: true, configured: true, available: 'unavailable', healthy: null, retired: false,
    last_http_status: 404, reason: 'x' };
  const facts = Object.fromEntries(diagnosisFacts(d).map((f) => [f.label, f]));
  assert.equal(facts['Admin switch'].value, 'Enabled');
  assert.equal(facts['Provider key'].value, 'Configured');
  assert.equal(facts['Provider answer'].value, 'Unavailable (HTTP 404)');
  assert.equal(facts['Provider answer'].tone, 'bad');
  assert.equal(facts['Health monitor'].value, 'Not monitored');
  assert.equal(facts['Lifecycle'].value, 'Current');
  assert.equal(diagnosisFacts({ ...d, available: 'output_rejected' })[2].tone, 'warn');
  assert.equal(availabilityLabel('rate_limited'), 'Rate limited');
  assert.deepEqual(diagnosisFacts(undefined), []);
});

test('retired models leave the active list and appear only in the collapsed history section', () => {
  const { active, retired } = splitRetired(MODELS.concat([M('gone', ['chat'], { lifecycle: 'retired' })]));
  assert.deepEqual(retired.map((m) => m.key), ['old', 'gone']);
  assert.ok(!active.some((m) => m.key === 'old' || m.key === 'gone'));
  const screen = src('app/admin/models.tsx');
  assert.ok(screen.includes('splitRetired') && screen.includes('retired-models') && screen.includes('showRetired'));
  assert.ok(screen.includes('diagnosisFacts') && screen.includes('m.diagnosis.reason'), 'the precise reason is shown');
});

test('the Auto-Pinger switch shows who decides and where it runs', () => {
  assert.equal(schedulerText({ policy: 'admin', enabled: false }), 'Off');
  assert.equal(schedulerText({ policy: 'off', enabled: false }), 'Off (forbidden by the server setting)');
  assert.equal(schedulerText({ policy: 'admin', enabled: true, active: true }), 'On, running on this instance');
  assert.equal(schedulerText({ policy: 'admin', enabled: true, active: false, leader: { holder: 'h-1', is_this_instance: false } }), 'On, running on another instance');
  const screen = src('app/admin/health.tsx');
  assert.ok(screen.includes('scheduler_enabled: on') && screen.includes('Alert.alert'), 'switching is confirmed');
  assert.ok(screen.includes('next_check_in_s') && screen.includes('sch.explanation') && screen.includes('leader'));
});

test('an older backend without the new fields is shown honestly (shared scope, scheduler policy)', async () => {
  const { budgetsShared, schedulerEnabled, schedulerPolicyText } = await import('../src/utils/aiAdmin.ts');
  assert.equal(budgetsShared({ scope: 'Shared. Settings, budgets (atomic reservations) ...' }), true);
  assert.equal(budgetsShared({ scope: 'Per instance. The circuit breaker ...' }), false);
  assert.equal(budgetsShared({ shared: false, scope: 'Shared.' }), false);          // the explicit field wins
  assert.equal(budgetsShared(undefined), false);
  assert.equal(schedulerEnabled({ running: true }), true);
  assert.equal(schedulerEnabled({ running: true, enabled: false }), false);
  assert.equal(schedulerPolicyText({ running: false }), 'Server setting AI_MONITOR_SCHEDULER');
  assert.equal(schedulerPolicyText({ policy: 'off' }), 'Server setting (forbidden)');
  assert.equal(schedulerText({ running: true }), 'On, running on this instance');
  assert.equal(schedulerText({ running: false }), 'Off');
  const screen = src('app/admin/budgets.tsx');
  assert.ok(screen.includes('budgetsShared(d)') && !screen.includes('d.shared ?'));
});
