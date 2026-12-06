// Startup lifecycle tests. Plain Node, no network, no production data:
//   npm run test:startup      (node --test tests/)
// Every dependency of the cold start (storage, token, GET /auth/me) is a fake.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PRODUCTION_API_URL,
  TimeoutError,
  bootstrapSession,
  resolveApiConfig,
  withTimeout,
} from '../src/startup/startup.ts';

const USER = { user_id: 'u1', onboarded: true };
const FAST = { storageTimeoutMs: 40, meTimeoutMs: 60, attempts: 2, retryDelayMs: 1 };

/** A device with a fake keystore and a fake server. `me` is called once per GET /auth/me. */
function device({ token = null, me = async () => USER, loadToken, initServer } = {}) {
  const d = {
    token,
    cleared: 0,
    meCalls: 0,
    logs: [],
    deps: null,
  };
  d.deps = {
    initServer: initServer ?? (async () => {}),
    isConfigured: () => true,
    loadToken: loadToken ?? (async () => d.token),
    fetchMe: async () => {
      d.meCalls += 1;
      return me(d.meCalls);
    },
    clearToken: async () => {
      d.cleared += 1;
      d.token = null;
    },
    sleep: async () => {},
    log: (event, fields) => d.logs.push({ event, fields }),
  };
  return d;
}
const apiError = (status, network = false, code) => Object.assign(new Error(`e${status}`), { status, network, code });
const never = () => new Promise(() => {});

// ---- API base URL --------------------------------------------------------

test('release build uses the production URL, ignoring a stale env value and a saved address', () => {
  const c = resolveApiConfig({
    envUrl: 'https://old-service.example.run.app',
    isDev: false,
    saved: 'http://192.168.1.20:8001',
  });
  assert.equal(c.base, PRODUCTION_API_URL);
  assert.equal(c.buildBase, PRODUCTION_API_URL);
  assert.equal(c.overrideEnabled, false);
  assert.equal(c.discardSaved, true);
});

test('release build with nothing set still has a non-empty production URL', () => {
  for (const envUrl of [undefined, '', '   ']) {
    const c = resolveApiConfig({ envUrl, isDev: false });
    assert.equal(c.base, PRODUCTION_API_URL);
  }
});

test('production URL is the live Render service over https', () => {
  assert.equal(PRODUCTION_API_URL, 'https://vocabist-api-staging.onrender.com');
});

test('development build defaults to production and honours env and a saved dev server', () => {
  assert.equal(resolveApiConfig({ isDev: true }).base, PRODUCTION_API_URL);
  assert.equal(resolveApiConfig({ isDev: true, envUrl: 'http://10.0.2.2:8001/api/' }).base, 'http://10.0.2.2:8001');
  const c = resolveApiConfig({ isDev: true, envUrl: 'http://10.0.2.2:8001', saved: 'https://dev.example.com/' });
  assert.equal(c.base, 'https://dev.example.com');
  assert.equal(c.discardSaved, false);
});

test('an empty or invalid saved address never replaces the URL', () => {
  for (const saved of ['', '   ', 'not a url', null, undefined]) {
    assert.equal(resolveApiConfig({ isDev: true, saved }).base, PRODUCTION_API_URL);
  }
});

test('ALLOW_SERVER_OVERRIDE=1 lets a release build use env and saved addresses', () => {
  const c = resolveApiConfig({ isDev: false, allowOverrideFlag: '1', envUrl: 'https://staging.example.com' });
  assert.equal(c.overrideEnabled, true);
  assert.equal(c.base, 'https://staging.example.com');
});

// ---- withTimeout -----------------------------------------------------------

test('withTimeout rejects a promise that never settles', async () => {
  await assert.rejects(withTimeout(never(), 20, 'x'), (e) => e instanceof TimeoutError);
});

test('withTimeout passes results and errors through and does not leave the late rejection unhandled', async () => {
  assert.equal(await withTimeout(Promise.resolve(7), 50, 'x'), 7);
  await assert.rejects(withTimeout(Promise.reject(new Error('boom')), 50, 'x'), /boom/);
  const late = new Promise((_, rej) => setTimeout(() => rej(new Error('late')), 40));
  await assert.rejects(withTimeout(late, 10, 'x'), TimeoutError);
  await new Promise((r) => setTimeout(r, 60)); // would crash the process if unhandled
});

// ---- cold start scenarios ---------------------------------------------------

test('fresh installation: no token -> signed-out, no network call', async () => {
  const d = device();
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'signed-out', reason: 'no-session' });
  assert.equal(d.meCalls, 0);
  assert.equal(d.cleared, 0);
});

test('valid saved session: signed-in with the server user', async () => {
  const d = device({ token: 't' });
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'signed-in', user: USER });
  assert.equal(d.meCalls, 1);
});

test('app closed and reopened repeatedly: every launch restores the session', async () => {
  const d = device({ token: 't' });
  for (let launch = 1; launch <= 8; launch++) {
    const r = await bootstrapSession(d.deps, FAST);
    assert.equal(r.kind, 'signed-in', `launch ${launch}`);
  }
  assert.equal(d.token, 't');
  assert.equal(d.meCalls, 8); // exactly one validation per launch
});

test('expired session (401): clears only the token and goes to sign-in', async () => {
  const d = device({ token: 't', me: async () => { throw apiError(401); } });
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'signed-out', reason: 'expired' });
  assert.equal(d.cleared, 1);
  assert.equal(d.token, null);
  assert.equal(d.meCalls, 1); // a rejection is final, no retry
});

test('invalid session (403) behaves like expired', async () => {
  const d = device({ token: 'bad', me: async () => { throw apiError(403); } });
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-out', reason: 'expired' });
});

test('no internet: recoverable error, token kept, one retry only', async () => {
  const d = device({ token: 't', me: async () => { throw apiError(0, true); } });
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'unreachable', reason: 'network' });
  assert.equal(d.cleared, 0);
  assert.equal(d.token, 't');
  assert.equal(d.meCalls, 2);
});

test('flaky network: first attempt fails, retry succeeds', async () => {
  const d = device({ token: 't', me: async (n) => { if (n === 1) throw apiError(0, true); return USER; } });
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-in', user: USER });
});

test('slow backend (request never answers): controlled timeout, no hang, token kept', async () => {
  const d = device({ token: 't', me: never });
  const t0 = Date.now();
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'unreachable', reason: 'timeout' });
  assert.ok(Date.now() - t0 < 1000);
  assert.equal(d.cleared, 0);
});

test('client-side request timeout (ApiError code=timeout) is reported as timeout', async () => {
  const d = device({ token: 't', me: async () => { throw apiError(0, true, 'timeout'); } });
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'unreachable', reason: 'timeout' });
});

test('backend temporarily unavailable (502/503/500): does not hang or log out', async () => {
  for (const status of [500, 502, 503, 504]) {
    const d = device({ token: 't', me: async () => { throw apiError(status); } });
    const r = await bootstrapSession(d.deps, FAST);
    assert.deepEqual(r, { kind: 'unreachable', reason: 'server' }, `status ${status}`);
    assert.equal(d.cleared, 0);
  }
});

test('backend recovers after the user retries (Retry button)', async () => {
  let up = false;
  const d = device({ token: 't', me: async () => { if (!up) throw apiError(503); return USER; } });
  assert.equal((await bootstrapSession(d.deps, FAST)).kind, 'unreachable');
  up = true;
  assert.equal((await bootstrapSession(d.deps, FAST)).kind, 'signed-in');
  assert.equal(d.token, 't');
});

test('profile request fails with a non-auth 4xx: recoverable, not a logout', async () => {
  const d = device({ token: 't', me: async () => { throw apiError(429); } });
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'unreachable', reason: 'server' });
  assert.equal(d.cleared, 0);
});

test('hung keystore read: bounded, signed-out, nothing deleted', async () => {
  const d = device({ token: 't', loadToken: never });
  const r = await bootstrapSession(d.deps, FAST);
  assert.deepEqual(r, { kind: 'signed-out', reason: 'unreadable' });
  assert.equal(d.cleared, 0);
  assert.equal(d.token, 't');
  assert.equal(d.meCalls, 0);
});

test('keystore read throws: signed-out, nothing deleted', async () => {
  const d = device({ token: 't', loadToken: async () => { throw new Error('keystore'); } });
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-out', reason: 'unreadable' });
  assert.equal(d.cleared, 0);
});

test('stale/invalid local data: hung or failing server-address read falls back and continues', async () => {
  for (const initServer of [never, async () => { throw new Error('corrupt storage'); }]) {
    const d = device({ token: 't', initServer });
    assert.equal((await bootstrapSession(d.deps, FAST)).kind, 'signed-in');
  }
});

test('no server configured: reported as config failure, not a spinner', async () => {
  const d = device({ token: 't' });
  d.deps.isConfigured = () => false;
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'unreachable', reason: 'config' });
  assert.equal(d.meCalls, 0);
});

test('clearToken failure still ends in signed-out', async () => {
  const d = device({ token: 't', me: async () => { throw apiError(401); } });
  d.deps.clearToken = async () => { throw new Error('keystore'); };
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-out', reason: 'expired' });
});

test('backgrounded and resumed: a later launch after expiry on the server signs out cleanly', async () => {
  let expired = false;
  const d = device({ token: 't', me: async () => { if (expired) throw apiError(401); return USER; } });
  assert.equal((await bootstrapSession(d.deps, FAST)).kind, 'signed-in');
  expired = true; // server-side expiry while the app was in the background
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-out', reason: 'expired' });
});

test('cached data present: stale local data does not trigger extra validation calls', async () => {
  const d = device({ token: 't' });
  await bootstrapSession(d.deps, FAST);
  await bootstrapSession(d.deps, FAST);
  assert.equal(d.meCalls, 2);
});

test('after logout (token removed) the next launch shows the welcome flow without a request', async () => {
  const d = device({ token: 't' });
  assert.equal((await bootstrapSession(d.deps, FAST)).kind, 'signed-in');
  await d.deps.clearToken(); // what signOut does to credentials
  assert.deepEqual(await bootstrapSession(d.deps, FAST), { kind: 'signed-out', reason: 'no-session' });
  assert.equal(d.meCalls, 1);
});

test('logs never contain the token', async () => {
  const d = device({ token: 'SECRET-TOKEN-VALUE', me: async () => { throw apiError(0, true); } });
  await bootstrapSession(d.deps, FAST);
  assert.ok(d.logs.length > 0);
  assert.ok(!JSON.stringify(d.logs).includes('SECRET-TOKEN-VALUE'));
});

test('worst-case duration is bounded', async () => {
  const d = device({ token: 't', me: never, initServer: never });
  const t0 = Date.now();
  await bootstrapSession(d.deps, FAST);
  // initServer 40 + two /auth/me attempts 2 x 60 + delay
  assert.ok(Date.now() - t0 < 500);
});
