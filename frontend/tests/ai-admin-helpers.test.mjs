// Pure AI admin helpers (src/utils/aiAdmin.ts): budgets, errors and model diagnostics, including malformed input.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  BUDGET_NEAR_LIMIT_RATIO, MONITOR_STALE_INTERVALS, adminErrorMessage, adminErrorText, blockReasons, budgetChangeCheck,
  budgetInUse, budgetLimit, budgetSourceLabel, budgetState, budgetUsePercent, budgetVersionForSave, canSelectForRouting,
  codeFromMessage, diagnosticExplanation, diagnosticStatus, diagnosticStatusLabel, diagnosticTone, effectiveBudgetSource,
  eligibleModels, errorCodeOf, errorRecommendation, httpStatusOf, isBlockedModel, isBudgetExhausted, isBudgetNearLimit,
  isRetiredModel, isStaleVersion, modelFacts, monitorFreshness, nextUtcMidnight, normalizeAdminError, remainingTokens,
  resetText, routingBlockReason, sanitizeText, stateErrorText, toTokenCount, tokensText, chainProblems,
} from '../src/utils/aiAdmin.ts';

// synthetic credentials, assembled at runtime so no secret-shaped literal is committed
const NV = 'nv' + 'api-' + 'AbCdEf0123456789xyz';
const SK = 's' + 'k-' + 'live0123456789abcdef';
const JWT = 'ey' + 'JhbGciOiJIUzI1NiJ9.' + 'eyJzdWIiOiIxIn0.' + 'c2lnbmF0dXJlMTIz';
const PG = 'postgres' + 'ql://user:' + 'hunter2' + '@db.example.com:5432/x';
const ApiErr = (status, message, detail, extra = {}) => ({ name: 'ApiError', status, message, detail, network: false, ...extra });
const NOW = new Date('2026-12-12T18:48:00Z');

// ---------------------------------------------------------------------------------------------- budgets
test('token counts: missing, null, NaN, Infinity and strings are null; negatives clamp to 0; fractions floor', () => {
  for (const v of [undefined, null, NaN, Infinity, -Infinity, '100', {}, [], true]) assert.equal(toTokenCount(v), null, String(v));
  assert.equal(toTokenCount(-5), 0);
  assert.equal(toTokenCount(12.9), 12);
  assert.equal(toTokenCount(0), 0);
  assert.equal(tokensText(1234567), '1,234,567');
  assert.equal(tokensText(null), '—');
  assert.equal(tokensText(NaN), '—');
});

test('remaining tokens = limit - used - reserved, never negative; no limit gives null', () => {
  assert.equal(remainingTokens(1000, 300, 200), 500);
  assert.equal(remainingTokens(1000, 900, 200), 0);
  assert.equal(remainingTokens(1000, null, undefined), 1000);
  assert.equal(remainingTokens(1000, -50, 'x'), 1000);
  for (const l of [null, undefined, 0, -10, NaN, '1000']) assert.equal(remainingTokens(l, 1, 1), null, String(l));
  assert.equal(budgetLimit({ daily_limit: 0 }), null);
  assert.equal(budgetLimit(null), null);
  assert.equal(budgetInUse({ used_today: 5, reserved_now: -3 }), 5);
  assert.equal(budgetInUse(undefined), 0);
});

test('effective source: admin, environment, default or none, whatever the server sends', () => {
  assert.equal(effectiveBudgetSource({ source: 'admin', daily_limit: 10 }), 'admin');
  assert.equal(effectiveBudgetSource({ source: ' ADMIN ', daily_limit: 10 }), 'admin');
  assert.equal(effectiveBudgetSource({ source: 'admin', daily_limit: null }), 'none');    // admin saved "no limit"
  assert.equal(effectiveBudgetSource({ source: 'admin_disabled', daily_limit: null }), 'none');
  assert.equal(effectiveBudgetSource({ source: 'environment', daily_limit: 10 }), 'environment');
  assert.equal(effectiveBudgetSource({ source: 'default', daily_limit: 10 }), 'default');
  assert.equal(effectiveBudgetSource({ source: null, daily_limit: null }), 'none');
  assert.equal(effectiveBudgetSource({ source: 42, daily_limit: 10 }), 'default');
  assert.equal(effectiveBudgetSource(undefined), 'none');
  assert.equal(budgetSourceLabel('admin'), 'Set by an admin');
  assert.equal(budgetSourceLabel('environment'), 'Server environment');
  assert.equal(budgetSourceLabel('default'), 'Built-in default');
  for (const s of [null, undefined, '', 'none', 'whatever']) assert.equal(budgetSourceLabel(s), 'No limit');
});

test('utilisation, near-limit and exhausted at the boundaries', () => {
  const B = (used, reserved = 0, extra = {}) => ({ daily_limit: 1000, used_today: used, reserved_now: reserved, ...extra });
  assert.equal(budgetUsePercent(B(300, 200)), 50);
  assert.equal(budgetUsePercent(B(5000)), 100);
  assert.equal(budgetUsePercent(B(0)), 0);
  assert.equal(budgetUsePercent({ daily_limit: null, used_today: 5 }), null);
  assert.equal(BUDGET_NEAR_LIMIT_RATIO, 0.8);
  assert.equal(budgetState(B(799)), 'ok');
  assert.equal(budgetState(B(800)), 'near_limit');
  assert.equal(budgetState(B(700, 100)), 'near_limit');          // reserved counts
  assert.equal(budgetState(B(999)), 'near_limit');
  assert.equal(budgetState(B(1000)), 'exhausted');
  assert.equal(budgetState(B(0, 0, { exhausted: true })), 'exhausted');  // the server's flag wins
  assert.equal(budgetState({ daily_limit: null, used_today: 10 ** 9 }), 'unlimited');
  assert.equal(budgetState(null), 'unlimited');
  assert.equal(budgetState(B(500), 0.5), 'near_limit');
  for (const bad of [0, 1, -1, NaN, 2]) assert.equal(budgetState(B(500), bad), 'ok', String(bad));   // falls back to 0.8
  assert.ok(isBudgetExhausted(B(1000)) && !isBudgetExhausted(B(10)));
  assert.ok(isBudgetNearLimit(B(900)) && !isBudgetNearLimit(B(1000)) && !isBudgetNearLimit(B(100)));
});

test('UTC reset: next midnight, countdown, invalid input', () => {
  assert.equal(nextUtcMidnight(NOW), '2026-12-13T00:00:00.000Z');
  assert.equal(nextUtcMidnight(new Date('2026-12-31T23:59:59Z')), '2027-01-01T00:00:00.000Z');
  assert.equal(nextUtcMidnight(new Date('2026-12-12T00:00:00Z')), '2026-12-13T00:00:00.000Z');
  assert.equal(nextUtcMidnight(new Date('bad')), '1970-01-02T00:00:00.000Z');
  assert.equal(resetText('2026-12-13T00:00:00+00:00', NOW), 'Resets in 5 h 12 min (00:00 UTC)');
  assert.equal(resetText(null, NOW), 'Resets in 5 h 12 min (00:00 UTC)');            // computed when missing
  assert.equal(resetText('not a date', NOW), 'Resets in 5 h 12 min (00:00 UTC)');
  assert.equal(resetText('2026-12-12T18:00:00Z', NOW), 'Resets in 0 min (00:00 UTC)'); // past: never negative
  assert.equal(resetText('2026-12-12T18:48:30Z', NOW), 'Resets in 1 min (00:00 UTC)'); // rounds up
  assert.equal(resetText(undefined, new Date('bad')), 'Resets at 00:00 UTC');
});

test('budget versions: what to send, and when the screen is stale', () => {
  assert.equal(budgetVersionForSave({ version: 3 }), 3);
  for (const v of [undefined, null, -1, NaN, '3']) assert.equal(budgetVersionForSave({ version: v }), v === -1 ? 0 : 0);
  assert.equal(budgetVersionForSave(null), 0);
  assert.equal(isStaleVersion(3, 3), false);
  assert.equal(isStaleVersion(3, 4), true);
  assert.equal(isStaleVersion(undefined, 0), false);          // both "never saved"
  assert.equal(isStaleVersion(null, 1), true);
  assert.equal(isStaleVersion('x', undefined), false);
});

test('a budget change is validated before it is sent', () => {
  const b = { task: 'classification', daily_limit: 1000, used_today: 300, reserved_now: 200, editable: true };
  const ok = budgetChangeCheck(b, '2,000');
  assert.deepEqual(ok, { ok: true, value: 2000, summary: '1,000 tokens → 2,000 tokens.' });
  const low = budgetChangeCheck(b, '500');
  assert.ok(low.ok && /500 tokens are already used or reserved/.test(low.warning));
  assert.deepEqual(budgetChangeCheck(b, '0'), { ok: true, value: 0, summary: '1,000 tokens → no limit.' });
  assert.deepEqual(budgetChangeCheck({ ...b, daily_limit: null }, '0'), { ok: false, error: 'That is already the limit.' });
  assert.equal(budgetChangeCheck(b, '1000').ok, false);
  for (const bad of ['', '-1', '1.5', 'abc', '99999999999']) assert.equal(budgetChangeCheck(b, bad).ok, false, bad);
  assert.equal(budgetChangeCheck({ ...b, editable: false }, '5').ok, false);
  assert.equal(budgetChangeCheck(null, '5').ok, false);
  assert.equal(budgetChangeCheck({ daily_limit: 5 }, '6').ok, false);   // no task
});

// ---------------------------------------------------------------------------------------------- errors
test('sanitising removes every credential shape and caps the length', () => {
  const raw = `upstream said: key ${NV}, Authorization: Bearer abc.def-123456, api_key=${SK}, jwt ${JWT}, dsn ${PG}, `
    + `password: hunter2, service_role, token=AAAABBBBCCCCDDDD, ${'Q'.repeat(48)}`;
  const s = sanitizeText(raw, 1000);
  for (const secret of [NV, SK, JWT, PG, 'hunter2', 'abc.def-123456', 'AAAABBBBCCCCDDDD', 'Q'.repeat(48), 'service_role']) {
    assert.ok(!s.includes(secret), `${secret} leaked: ${s}`);
  }
  assert.ok(s.startsWith('upstream said: key [redacted]') && s.includes('Authorization: [redacted]'));
  assert.equal(sanitizeText('a\n\n b\t c'), 'a b c');
  const long = 'word '.repeat(80);
  assert.equal(sanitizeText(long).length, 200);
  assert.ok(sanitizeText(long).endsWith('…'));
  assert.equal(sanitizeText(long, 50).length, 50);
  assert.equal(sanitizeText('x'.repeat(300)), '[redacted]');              // one long opaque string looks like a key
  for (const v of [null, undefined, 5, {}, ['a']]) assert.equal(sanitizeText(v), '');
  assert.equal(sanitizeText('model not found on endpoint'), 'model not found on endpoint');    // ordinary text kept
  assert.equal(sanitizeText('nvidia/nemotron-3.5-bolt-e4b'), 'nvidia/nemotron-3.5-bolt-e4b');
});

test('codes and HTTP statuses are extracted only when they have a safe shape', () => {
  assert.equal(errorCodeOf(ApiErr(409, 'x', { code: 'ai_state_conflict' })), 'ai_state_conflict');
  assert.equal(errorCodeOf({ error: 'model_unavailable' }), 'model_unavailable');
  assert.equal(errorCodeOf('model_unavailable HTTP 404: model not found on endpoint'), 'model_unavailable');
  assert.equal(errorCodeOf({ error: 'DROP TABLE x;' }), null);
  assert.equal(errorCodeOf({ error: 'x'.repeat(80) }), null);
  assert.equal(errorCodeOf(null), null);
  assert.equal(httpStatusOf(ApiErr(503, 'x')), 503);
  assert.equal(httpStatusOf({ status: 'UNAVAILABLE', http_status: 404 }), 404);
  assert.equal(httpStatusOf({ detail: { http_status: 429 } }), 429);
  assert.equal(httpStatusOf('NVIDIA error 422'), 422);
  assert.equal(httpStatusOf('NVIDIA model retired (HTTP 410)'), 410);
  for (const v of [{ status: 0 }, { status: 99 }, { status: 600 }, { status: 404.5 }, { http_status: '404' }, 'no status', undefined]) {
    assert.equal(httpStatusOf(v), null, JSON.stringify(v));
  }
  assert.equal(codeFromMessage('could not parse JSON from model output'), 'malformed_output');
  assert.equal(codeFromMessage('translation is not in fr'), 'malformed_output');
  assert.equal(codeFromMessage('NVIDIA rate limited'), 'rate_limited');
  assert.equal(codeFromMessage('NVIDIA model retired (HTTP 410)'), 'model_retired');
  assert.equal(codeFromMessage('model not found on endpoint'), 'model_unavailable');
  assert.equal(codeFromMessage('NVIDIA request timed out'), 'timeout');
  assert.equal(codeFromMessage('NVIDIA_API_KEY is not configured'), 'configuration_error');
  assert.equal(codeFromMessage(''), null);
  assert.equal(codeFromMessage(undefined), null);
});

test('409, 429, 503, auth and model unavailability are told apart', () => {
  const cases = [
    [ApiErr(409, 'This setting was changed meanwhile.', { code: 'ai_state_conflict', message: 'x' }), 'conflict'],
    [ApiErr(409, 'conflict'), 'conflict'],
    [ApiErr(429, 'Too many requests'), 'rate_limited'],
    [ApiErr(503, 'x', { code: 'ai_state_unavailable', message: 'AI settings…' }), 'service_unavailable'],
    [ApiErr(503, 'Service Unavailable'), 'service_unavailable'],
    [ApiErr(401, 'Not authenticated'), 'unauthenticated'],
    [ApiErr(403, 'Admin access required'), 'forbidden'],
    [ApiErr(0, 'offline', undefined, { network: true }), 'network'],
    [ApiErr(0, 'timeout', undefined, { network: true, code: 'timeout' }), 'timeout'],
    [{ status: 'UNAVAILABLE', error: 'model_unavailable', http_status: 404 }, 'model_unavailable'],
    [{ status: 'UNAVAILABLE', error: 'model_unavailable', http_status: 410 }, 'model_retired'],
    [{ status: 'UNAVAILABLE', error: 'model_unavailable', http_status: 422 }, 'bad_request'],
    [{ error: 'auth_error', http_status: 403 }, 'credentials_rejected'],
    [{ error: 'rate_limited', http_status: 429 }, 'rate_limited'],
    [{ error: 'malformed_output' }, 'output_rejected'],
    [{ error: 'retired' }, 'model_retired'],
    ['NVIDIA server error 502', 'provider_error'],
    ['could not parse JSON from model output', 'output_rejected'],
    ['daily token budget for classification is used up', 'budget_exhausted'],
    [ApiErr(400, 'Unknown task'), 'bad_request'],
    [ApiErr(418, 'teapot'), 'unknown'],
  ];
  for (const [input, kind] of cases) assert.equal(normalizeAdminError(input).kind, kind, JSON.stringify(input));
  for (const v of [undefined, null, 5, {}, []]) assert.equal(normalizeAdminError(v).kind, 'unknown');
});

test('admin messages are actionable and never carry a secret', () => {
  assert.match(adminErrorText(ApiErr(409, 'x', { code: 'ai_state_conflict' })), /changed this meanwhile/);
  assert.match(adminErrorText(ApiErr(503, 'x', { code: 'ai_state_unavailable' })), /nothing was saved/);
  assert.match(adminErrorText(ApiErr(429, 'x')), /rate limiting/);
  assert.match(adminErrorText(ApiErr(0, 'x', undefined, { network: true })), /No connection/);
  assert.match(adminErrorText({ error: 'malformed_output' }), /not a provider outage/);
  assert.equal(adminErrorText(ApiErr(400, 'Models [x] lack the required capability')), 'Models [x] lack the required capability');
  assert.equal(adminErrorText(ApiErr(404, 'Unknown model')), 'Unknown model');
  assert.equal(adminErrorText(ApiErr(418, ''), 'Could not save.'), 'Could not save.');
  // a client-side exception never shows its internal message
  assert.equal(adminErrorText(new TypeError('cannot read x of undefined'), 'Could not save.'), 'Could not save.');
  assert.equal(adminErrorText(undefined), 'The request failed.');
  const leaky = adminErrorText(ApiErr(400, `bad key ${NV} Bearer ${SK}`));
  assert.ok(!leaky.includes(NV) && !leaky.includes(SK) && leaky.includes('[redacted]'));
  assert.ok(!normalizeAdminError(`Authorization: Bearer ${JWT}`).message.includes(JWT));
  assert.match(stateErrorText(409, 'x', { code: 'ai_state_conflict' }), /changed this meanwhile/);
  assert.match(stateErrorText(0, ''), /No connection/);
  assert.equal(stateErrorText(400, 'Unknown task'), 'Unknown task');
  assert.match(errorRecommendation(normalizeAdminError({ error: 'model_unavailable', http_status: 404 })), /disable the model/);
  assert.match(errorRecommendation(normalizeAdminError(ApiErr(429, ''))), /do not disable/);
  assert.equal(errorRecommendation(normalizeAdminError(ApiErr(418, ''))), null);
  assert.equal(adminErrorMessage({ kind: 'unknown', status: null, code: null, message: '' }, 'F'), 'F');
});

// ---------------------------------------------------------------------------------------------- diagnostics
const M = (over = {}) => ({ key: 'bolt', display_name: 'Bolt', capabilities: ['chat'], enabled: true, status: 'AVAILABLE',
  status_reason: '', routable: true, routing_blockers: [], retired: null, lifecycle: 'active', failure_count: 0, ...over });
const fresh = (status, extra = {}) => ({ status, last_checked: '2026-12-12T18:47:00Z', interval_s: 60, ...extra });

test('retired and blocked models are recognised however they are marked', () => {
  assert.ok(isRetiredModel(M({ retired: 'HTTP 410' })) && isRetiredModel(M({ lifecycle: 'retired' })) && isRetiredModel(M({ retired: true })));
  assert.ok(!isRetiredModel(M({ retired: '  ' })) && !isRetiredModel(M()) && !isRetiredModel(null));
  assert.ok(isBlockedModel(M({ routing_blockers: ['4096 dimensions'] })));
  assert.ok(!isBlockedModel(M({ routing_blockers: ['x'], retired: 'HTTP 410' })));       // retired wins
  assert.deepEqual(blockReasons(M({ routing_blockers: ['a', '', null, 5, ' '] })), ['a']);
  assert.deepEqual(blockReasons(M({ routing_blockers: 'not a list' })), []);
});

test('routing selection: retired, blocked, unroutable or incapable models are never selectable', () => {
  assert.ok(canSelectForRouting(M(), 'chat'));
  assert.equal(routingBlockReason(M({ retired: 'HTTP 410' }), 'chat'), 'Bolt is retired by its provider.');
  assert.match(routingBlockReason(M({ routing_blockers: ['4096 dimensions'] }), 'chat'), /cannot be routed: 4096 dimensions/);
  assert.equal(routingBlockReason(M({ routable: false }), 'chat'), 'Bolt cannot be routed.');
  assert.match(routingBlockReason(M(), 'embedding'), /lacks the "embedding" capability/);
  assert.match(routingBlockReason(M({ capabilities: null }), 'chat'), /lacks/);
  assert.equal(routingBlockReason(null), 'Unknown model.');
  assert.equal(routingBlockReason({ display_name: 'x' }), 'Unknown model.');
  assert.ok(canSelectForRouting(M({ enabled: false }), 'chat'), 'a disabled but routable model can still be placed in a chain');
  // the chain editor and validator use the same rule
  const models = [M(), M({ key: 'old', retired: 'HTTP 410' }), M({ key: 'gone', lifecycle: 'retired' })];
  assert.deepEqual(eligibleModels('chat', models, []).map((m) => m.key), ['bolt']);
  assert.match(chainProblems('classification', 'chat', ['gone'], models).join(' '), /retired/);
});

test('monitor freshness: none, fresh, stale, future or unknown age', () => {
  assert.equal(monitorFreshness(null, NOW), 'none');
  assert.equal(monitorFreshness({ status: 'UNKNOWN', last_checked: '2026-12-12T18:47:00Z' }, NOW), 'none');
  assert.equal(monitorFreshness({ status: 'AVAILABLE' }, NOW), 'none');
  assert.equal(monitorFreshness(fresh('AVAILABLE'), NOW), 'fresh');
  assert.equal(MONITOR_STALE_INTERVALS, 3);
  assert.equal(monitorFreshness(fresh('AVAILABLE', { last_checked: '2026-12-12T18:45:00Z' }), NOW), 'fresh');   // 3 intervals
  assert.equal(monitorFreshness(fresh('AVAILABLE', { last_checked: '2026-12-12T18:44:59Z' }), NOW), 'stale');
  assert.equal(monitorFreshness(fresh('AVAILABLE', { interval_s: null, last_checked: '2026-12-12T18:34:00Z' }), NOW), 'fresh');  // 15 min
  assert.equal(monitorFreshness(fresh('AVAILABLE', { last_checked: '2026-12-12T19:00:00Z' }), NOW), 'stale');   // in the future
  assert.equal(monitorFreshness(fresh('AVAILABLE', { last_checked: 'garbage' }), NOW), 'stale');
  assert.equal(monitorFreshness(fresh('AVAILABLE')), 'stale');                                                    // no "now"
});

test('enabled, configured, available, healthy and retired stay separate facts', () => {
  const f = modelFacts(M({ status: 'UNAVAILABLE', status_reason: 'model not found on endpoint', failure_count: 3 }), null, NOW);
  assert.deepEqual(f, { enabled: true, configured: true, availability: 'unavailable', health: 'unknown', monitor: 'none',
    retired: false, blocked: false, errorKind: 'model_unavailable' });
  assert.equal(modelFacts(M({ status: 'UNAVAILABLE', status_reason: 'provider API key not configured' })).configured, false);
  assert.equal(modelFacts(M({ enabled: false })).enabled, false);
  assert.equal(modelFacts(M({ routing_blockers: ['x'] })).enabled, false);           // a blocked model is never "enabled"
  assert.equal(modelFacts(M(), fresh('AVAILABLE'), NOW).health, 'healthy');
  assert.equal(modelFacts(M(), fresh('RATE_LIMITED'), NOW).health, 'degraded');
  assert.equal(modelFacts(M(), fresh('UNAVAILABLE'), NOW).health, 'unhealthy');
  assert.equal(modelFacts(M(), fresh('UNAVAILABLE', { error_category: 'malformed_output' }), NOW).health, 'degraded');
  assert.equal(modelFacts(M(), fresh('UNAVAILABLE', { last_checked: '2026-12-01T00:00:00Z' }), NOW).health, 'unknown');  // stale
  assert.equal(modelFacts(undefined).availability, 'unknown');
});

test('a model whose answer fails Vocabist validation is degraded, never an outage', () => {
  for (const reason of ['could not parse JSON from model output', 'translation is not in fr', 'model returned no usable vocabulary entries',
    'malformed_output: model output is not valid JSON']) {
    const m = M({ status: 'UNAVAILABLE', status_reason: reason, failure_count: 3 });
    assert.equal(modelFacts(m).availability, 'degraded', reason);
    assert.equal(diagnosticStatus(m), 'degraded', reason);
    assert.match(diagnosticExplanation(m), /not a provider outage.*3 failures in a row/);
  }
  assert.equal(diagnosticStatus(M({ status: 'UNAVAILABLE', status_reason: 'NVIDIA rate limited' })), 'degraded');
});

test('the displayed status follows the order retired > blocked > unconfigured > disabled > health > provider answer', () => {
  const cases = [
    [M({ retired: 'HTTP 410, end of life 2026-10-15', status: 'UNAVAILABLE' }), null, 'retired'],
    [M({ routing_blockers: ['4096 dimensions'], status: 'DISABLED' }), null, 'blocked'],
    [M({ status: 'UNAVAILABLE', status_reason: 'provider API key not configured' }), null, 'unconfigured'],
    [M({ enabled: false, status: 'DISABLED', status_reason: 'disabled by admin' }), fresh('UNAVAILABLE'), 'disabled'],
    [M({ status: 'UNAVAILABLE', status_reason: 'model not found on endpoint' }), null, 'unavailable'],
    [M({ status: 'UNAVAILABLE', status_reason: 'NVIDIA model retired (HTTP 410)' }), null, 'unavailable'],
    [M({ status: 'UNAVAILABLE', status_reason: 'model not found on endpoint' }), fresh('AVAILABLE'), 'degraded'],
    [M(), fresh('UNAVAILABLE'), 'unavailable'],
    [M(), fresh('DEGRADED'), 'degraded'],
    [M(), fresh('AVAILABLE'), 'healthy'],
    [M(), fresh('AVAILABLE', { last_checked: '2026-12-01T00:00:00Z' }), 'available'],   // stale check ignored
    [M(), null, 'available'],
    [M({ status: 'UNKNOWN' }), null, 'unknown'],
    [M({ status: 'UNAVAILABLE', status_reason: '' }), null, 'unavailable'],
    [M({ status: 'something new', status_reason: '' }), null, 'unknown'],
  ];
  for (const [m, mon, want] of cases) assert.equal(diagnosticStatus(m, mon, NOW), want, JSON.stringify([m.status, m.status_reason, mon?.status]));
  assert.equal(diagnosticStatus(null), 'unknown');
  assert.equal(diagnosticStatusLabel('unknown'), 'Not checked yet');
  assert.equal(diagnosticTone('healthy'), 'ok');
  assert.equal(diagnosticTone('degraded'), 'warn');
  assert.equal(diagnosticTone('unavailable'), 'bad');
  assert.equal(diagnosticTone('retired'), 'neutral');
});

test('explanations are specific, mention stale checks and never leak secrets', () => {
  assert.match(diagnosticExplanation(M({ retired: 'HTTP 410, end of life 2026-10-15' })), /Retired by the provider \(HTTP 410, end of life 2026-10-15\)/);
  assert.match(diagnosticExplanation(M({ routing_blockers: ['returns 4096 dimensions'] })), /Cannot be enabled: returns 4096 dimensions/);
  assert.match(diagnosticExplanation(M({ status: 'UNAVAILABLE', status_reason: 'model not found on endpoint', failure_count: 1 })),
    /no endpoint for this model.*1 failure in a row/);
  assert.match(diagnosticExplanation(M({ status: 'UNAVAILABLE', status_reason: 'provider API key not configured' })), /no API key/);
  assert.match(diagnosticExplanation(M({ enabled: false }), fresh('AVAILABLE', { last_checked: '2026-01-01T00:00:00Z' }), NOW),
    /Disabled by an admin.*out of date/);
  assert.match(diagnosticExplanation(M(), fresh('AVAILABLE'), NOW), /latest health check succeeded/);
  assert.match(diagnosticExplanation(M({ status: 'UNKNOWN' })), /No call or health check/);
  assert.equal(diagnosticExplanation(undefined), 'Unknown model.');
  const leak = diagnosticExplanation(M({ retired: `HTTP 410 ${NV}` }));
  assert.ok(!leak.includes(NV));
  assert.ok(!diagnosticExplanation(M({ routing_blockers: [`key ${SK}`] })).includes(SK));
});

test('helpers are pure: inputs are never mutated and results are deterministic', () => {
  const b = Object.freeze({ task: 't', daily_limit: 1000, used_today: 10, reserved_now: 5, version: 2 });
  const m = Object.freeze(M({ status: 'UNAVAILABLE', status_reason: 'NVIDIA rate limited', routing_blockers: Object.freeze([]) }));
  const mon = Object.freeze(fresh('AVAILABLE'));
  const runAll = () => JSON.stringify([budgetState(b), budgetUsePercent(b), budgetChangeCheck(b, '20'), resetText(null, NOW),
    modelFacts(m, mon, NOW), diagnosticStatus(m, mon, NOW), diagnosticExplanation(m, mon, NOW), normalizeAdminError(ApiErr(503, 'x'))]);
  assert.equal(runAll(), runAll());
  const src = readFileSync(new URL('../src/utils/aiAdmin.ts', import.meta.url), 'utf8');
  assert.ok(!/\bfetch\(|AsyncStorage|localStorage|from 'react'|useState|useEffect|@\/src\/api/.test(src), 'no I/O or React in the helpers');
});

test('sanitising keeps safe diagnostics: codes, HTTP status, request ids, model ids, endpoint paths', () => {
  const hex32 = '3f2a9c0d4b5e6f708192a3b4c5d6e7f8';                  // the gateway's request_id (uuid4().hex)
  const uuid = '0b6e2c1a-9f3d-4e5a-8b7c-1d2e3f4a5b6c';
  const line = `model_unavailable HTTP 404: model not found on endpoint (request ${hex32}, event ${uuid}, `
    + 'nvidia/nemotron-3.5-rerank-1b at /v1/retrieval/nvidia/nemotron-3.5-rerank-1b/reranking)';
  assert.equal(sanitizeText(line, 1000), line);
  const n = normalizeAdminError(line);
  assert.equal(n.code, 'model_unavailable');
  assert.equal(n.status, 404);
  assert.ok(n.message.includes(hex32) && n.message.includes(uuid));
});

test('sanitising removes Basic auth, cookies, query-string keys and keys inside JSON bodies', () => {
  const basic = 'Basic ' + 'dXNlcjpwYXNzd29yZDEyMzQ=';
  const raw = `{"error":"denied","authorization":"${basic}","api_key":"${SK}"} cookie=session=${'a1'.repeat(10)} `
    + `GET /v1/models?api_key=${NV}&x=1 password=${'p@ss' + 'w0rd!'}`;
  const s = sanitizeText(raw, 1000);
  for (const secret of [basic.split(' ')[1], SK, NV, 'a1a1a1a1a1', 'p@ssw0rd!']) assert.ok(!s.includes(secret), `${secret} leaked: ${s}`);
  assert.ok(s.includes('"error":"denied"'), 'the safe part of the body is kept');
  const json = sanitizeText('{"token":"short123","password": "hunter22", "secret":"x9"}');
  for (const v of ['short123', 'hunter22', 'x9"']) assert.ok(!json.includes(v), `${v} leaked: ${json}`);
  assert.ok(json.includes('"token":"[redacted]'));
  assert.ok(sanitizeText(raw).length <= 200);
});

test('the helper source holds none of the strings the APK check refuses in the bundle', () => {
  const src = readFileSync(new URL('../src/utils/aiAdmin.ts', import.meta.url), 'utf8');
  const bad = /trycloudflare\.com|ngrok|(^|[^0-9])192\.168\.[0-9]+\.[0-9]+|nvapi-[A-Za-z0-9_-]{10,}|SUPABASE_SERVICE_ROLE|service_role|emergentagent/;
  assert.ok(!bad.test(src), 'verify-apk.sh would fail the release build');
  assert.equal(sanitizeText('uses the ' + 'service' + '_role key'), 'uses the [redacted] key');
});

test('a provider-degraded hosted function is an outage, never "refused as invalid"', () => {
  const line = 'model_degraded HTTP 400: NVIDIA hosted function for this model is degraded and cannot be invoked';
  const n = normalizeAdminError(line);
  assert.equal(n.kind, 'provider_degraded');
  assert.equal(n.status, 400);
  assert.equal(normalizeAdminError({ error: 'model_degraded', http_status: 400 }).kind, 'provider_degraded');
  // the old backend stored only the provider's text: the same reading
  assert.equal(normalizeAdminError("Function id 'x': DEGRADED function cannot be invoked").kind, 'provider_degraded');
  assert.match(adminErrorText({ error: 'model_degraded', http_status: 400 }), /provider outage/);
  assert.match(errorRecommendation(n), /fall back/);
  const m = M({ status: 'UNAVAILABLE', status_reason: line, failure_count: 6 });
  assert.equal(diagnosticStatus(m), 'unavailable');
  assert.match(diagnosticExplanation(m), /provider outage.*6 failures in a row/);
  // a genuine invalid request is still a refused request
  assert.equal(normalizeAdminError({ error: 'bad_request', http_status: 400 }).kind, 'bad_request');
});
