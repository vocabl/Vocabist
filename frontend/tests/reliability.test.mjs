// Phase 9 (performance and reliability): query retries, session expiry while the app is open,
// cache clearing on account change, and the end of a practice session. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { isSessionExpiry, shouldRetryQuery } from '../src/utils/requestPolicy.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('queries retry once for offline, timeout and server errors, never for a 4xx answer', () => {
  assert.equal(shouldRetryQuery(0, { status: 0, network: true }), true);
  assert.equal(shouldRetryQuery(0, { status: 503, network: false }), true);
  assert.equal(shouldRetryQuery(0, { status: 429, network: false }), true);
  assert.equal(shouldRetryQuery(0, { status: 408, network: false }), true);
  for (const s of [400, 401, 403, 404, 409, 422]) assert.equal(shouldRetryQuery(0, { status: s, network: false }), false, String(s));
  assert.equal(shouldRetryQuery(1, { status: 503, network: false }), false);   // only one retry
  assert.equal(shouldRetryQuery(0, new Error('parse')), true);
  assert.match(src('app/_layout.tsx'), /retry: \(n, e\) => shouldRetryQuery\(n, e\)/);
});

test('a 401 with a token re-checks the session; sign-in endpoints never do', () => {
  assert.equal(isSessionExpiry(401, '/home/summary?tz=x', true), true);
  assert.equal(isSessionExpiry(401, '/auth/login', true), false);
  assert.equal(isSessionExpiry(401, '/auth/me', true), false);              // no loop through refresh()
  assert.equal(isSessionExpiry(401, '/words', false), false);
  assert.equal(isSessionExpiry(403, '/words', true), false);
  const c = src('src/api/client.ts');
  assert.match(c, /isSessionExpiry\(res\.status, path, !!headers\.Authorization\)/);
  const a = src('src/auth/AuthContext.tsx');
  assert.match(a, /onSessionExpiry\(\(\) => \{ void refresh\(\); \}\)/);
  // refresh() is single flight and signs out only on 401/403 from /auth/me, clearing cached data
  assert.match(a, /createSingleFlight\(async \(\) => \{/);
  assert.match(a, /await setToken\(null\)\.catch\(\(\) => \{\}\);\s*await forgetLocalData\(\)/);
});

test('requests in flight are cancelled before the cache is cleared for another account', () => {
  const a = src('src/auth/AuthContext.tsx');
  assert.match(a, /await qc\.cancelQueries\(\)\.catch\(\(\) => \{\}\);\s*\/\/[^\n]*\n?\s*qc\.clear\(\);|await qc\.cancelQueries\(\)\.catch\(\(\) => \{\}\);\s*qc\.clear\(\);/);
  assert.equal((a.match(/qc\.cancelQueries\(\)/g) || []).length, 2);
});

test('finishing a session: once, optional reads together, none when offline', () => {
  const s = src('app/session.tsx');
  assert.match(s, /if \(finishingRef\.current\) return;/);
  assert.match(s, /finishingRef\.current = false;/);                       // reset for a new session
  assert.match(s, /offline \? \[null, null\] : await Promise\.all\(\[/);
  // the server still decides what counts: /practice/complete is the only write
  assert.equal((s.match(/'\/practice\/complete'/g) || []).length, 1);
});
