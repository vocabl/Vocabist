// Second-launch / startup lifecycle regression tests (plain Node, no network).
//   npm run test:startup
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  NetworkFailure,
  ROUTE_HOME,
  ROUTE_ONBOARDING,
  ROUTE_WELCOME,
  bootstrapSession,
  createSingleFlight,
  createSplashGuard,
  createTrace,
  exchange,
  resumeAction,
  routeFor,
  sanitizeFields,
} from '../src/startup/startup.ts';

const FAST = { storageTimeoutMs: 40, meTimeoutMs: 60, attempts: 2, retryDelayMs: 1 };
const apiError = (status, network = false, code) => Object.assign(new Error(`e${status}`), { status, network, code });
const never = () => new Promise(() => {});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** A phone: persistent token store + server. Survives "app restarts" (new bootstrap calls). */
function phone() {
  const p = {
    token: null,
    server: { sessions: new Map(), up: true, hang: false, bodyHang: false },
    loadCalls: 0,
    storageBroken: false,
    cleared: 0,
  };
  p.deps = () => ({
    initServer: async () => {},
    isConfigured: () => true,
    loadToken: async () => {
      p.loadCalls += 1;
      if (p.storageBroken) throw new Error('keystore failure');
      return p.token;
    },
    fetchMe: async () => {
      if (p.server.hang) return never();
      if (!p.server.up) throw apiError(0, true);
      const user = p.server.sessions.get(p.token);
      if (!user) throw apiError(401);
      return user;
    },
    clearToken: async () => {
      p.cleared += 1;
      p.token = null;
    },
    sleep: async () => {},
    log: () => {},
  });
  p.login = (user) => {
    p.token = `t-${Math.random()}`;
    p.server.sessions.set(p.token, user);
  };
  return p;
}
const HOME_USER = { user_id: 'u1', onboarded: true };
const NEW_USER = { user_id: 'u2', onboarded: false };

/** Launch the app: bootstrap, then the route the guard + Index would choose from '/'. */
async function launch(p) {
  const r = await bootstrapSession(p.deps(), FAST);
  const status = r.kind === 'unreachable' ? 'unreachable' : 'ready';
  const user = r.kind === 'signed-in' ? r.user : null;
  return { r, status, user, route: routeFor(status, user, undefined) };
}

// ---- The second-launch bug: signed-in user at the root URL --------------------------

test('REGRESSION: signed-in, onboarded user opening the app at "/" is sent Home (was an endless spinner)', () => {
  for (const seg of [undefined, '', 'index']) {
    assert.equal(routeFor('ready', HOME_USER, seg), ROUTE_HOME, `segment ${JSON.stringify(seg)}`);
  }
});

test('every ready state at the root URL resolves to a destination (never left on the placeholder)', () => {
  for (const user of [null, HOME_USER, NEW_USER]) {
    for (const seg of [undefined, '', 'index']) {
      assert.notEqual(routeFor('ready', user, seg), null, `user=${JSON.stringify(user)} seg=${seg}`);
    }
  }
});

test('routeFor: complete decision table', () => {
  assert.equal(routeFor('booting', HOME_USER, undefined), null);
  assert.equal(routeFor('unreachable', null, undefined), null);
  assert.equal(routeFor('ready', null, undefined), ROUTE_WELCOME);
  assert.equal(routeFor('ready', null, '(auth)'), null);
  assert.equal(routeFor('ready', null, '(tabs)'), ROUTE_WELCOME);
  assert.equal(routeFor('ready', NEW_USER, undefined), ROUTE_ONBOARDING);
  assert.equal(routeFor('ready', NEW_USER, '(auth)'), ROUTE_ONBOARDING);
  assert.equal(routeFor('ready', NEW_USER, 'onboarding'), null);
  assert.equal(routeFor('ready', HOME_USER, '(auth)'), ROUTE_HOME);
  assert.equal(routeFor('ready', HOME_USER, 'onboarding'), ROUTE_HOME);
  assert.equal(routeFor('ready', HOME_USER, '(tabs)'), null);
  assert.equal(routeFor('ready', HOME_USER, 'word'), null);
});

test('routeFor settles: following its answer never produces a second redirect', () => {
  const seg = { [ROUTE_WELCOME]: '(auth)', [ROUTE_ONBOARDING]: 'onboarding', [ROUTE_HOME]: '(tabs)' };
  for (const user of [null, HOME_USER, NEW_USER]) {
    for (const start of [undefined, 'index', '(auth)', 'onboarding', '(tabs)']) {
      const to = routeFor('ready', user, start);
      if (to) assert.equal(routeFor('ready', user, seg[to]), null, `loop for ${JSON.stringify(user)} from ${start}`);
    }
  }
});

// ---- Launch sequences ------------------------------------------------------------

test('first launch without a saved token opens Welcome', async () => {
  const p = phone();
  const l = await launch(p);
  assert.equal(l.r.kind, 'signed-out');
  assert.equal(l.route, ROUTE_WELCOME);
});

test('first launch, login, close, second launch: lands on Home', async () => {
  const p = phone();
  assert.equal((await launch(p)).route, ROUTE_WELCOME); // launch 1
  p.login(HOME_USER); // user signs in; the guard then moves them from (auth) to Home
  assert.equal(routeFor('ready', HOME_USER, '(auth)'), ROUTE_HOME);
  const second = await launch(p); // launch 2: the failing case on the phone
  assert.equal(second.r.kind, 'signed-in');
  assert.equal(second.route, ROUTE_HOME);
  for (let i = 0; i < 5; i++) assert.equal((await launch(p)).route, ROUTE_HOME); // and every later launch
});

test('second launch, new user who has not finished onboarding: Onboarding', async () => {
  const p = phone();
  p.login(NEW_USER);
  assert.equal((await launch(p)).route, ROUTE_ONBOARDING);
});

test('second launch with an expired/invalid session: Welcome, and only the token is removed', async () => {
  const p = phone();
  p.login(HOME_USER);
  p.server.sessions.clear(); // server no longer knows the token
  const l = await launch(p);
  assert.deepEqual(l.r, { kind: 'signed-out', reason: 'expired' });
  assert.equal(l.route, ROUTE_WELCOME);
  assert.equal(p.token, null);
  assert.equal(p.cleared, 1);
});

test('second launch without internet: connection error, session kept; Retry re-runs the checks and recovers', async () => {
  const p = phone();
  p.login(HOME_USER);
  p.server.up = false;
  const first = await launch(p);
  assert.equal(first.status, 'unreachable');
  assert.equal(first.route, null); // the Retry screen is shown instead of a redirect
  assert.ok(p.token);
  const readsBefore = p.loadCalls;
  p.server.up = true; // connection returns; user taps Retry
  const retried = await launch(p);
  assert.ok(p.loadCalls > readsBefore, 'Retry must read the session again');
  assert.equal(retried.route, ROUTE_HOME);
});

test('storage read failure on second launch: Welcome, nothing deleted', async () => {
  const p = phone();
  p.login(HOME_USER);
  p.storageBroken = true;
  const l = await launch(p);
  assert.deepEqual(l.r, { kind: 'signed-out', reason: 'unreadable' });
  assert.equal(l.route, ROUTE_WELCOME);
  assert.equal(p.cleared, 0);
  assert.ok(p.token);
  p.storageBroken = false; // next launch the keystore works again
  assert.equal((await launch(p)).route, ROUTE_HOME);
});

test('/auth/me never answers: controlled timeout, Retry screen, session kept', async () => {
  const p = phone();
  p.login(HOME_USER);
  p.server.hang = true;
  const t0 = Date.now();
  const l = await launch(p);
  assert.equal(l.r.reason, 'timeout');
  assert.equal(l.status, 'unreachable');
  assert.ok(Date.now() - t0 < 1000);
  assert.ok(p.token);
});

// ---- HTTP exchange: response-body timeout ----------------------------------------------

test('response body that never finishes: request times out (headers arrived, body stalls)', async () => {
  const fetchImpl = async () => ({ status: 200, ok: true, text: never });
  const t0 = Date.now();
  await assert.rejects(
    exchange(fetchImpl, 'https://x/api/auth/me', { method: 'GET', headers: {} }, 60),
    (e) => e instanceof NetworkFailure && e.code === 'timeout',
  );
  assert.ok(Date.now() - t0 < 500);
});

test('fetch that ignores the abort signal and never answers: still times out', async () => {
  await assert.rejects(
    exchange(() => never(), 'https://x', { method: 'GET', headers: {} }, 50),
    (e) => e instanceof NetworkFailure && e.code === 'timeout',
  );
});

test('exchange: abort is signalled on timeout so the platform can cancel the request', async () => {
  let signal;
  const fetchImpl = (_u, init) => {
    signal = init.signal;
    return never();
  };
  await assert.rejects(exchange(fetchImpl, 'https://x', { method: 'GET', headers: {} }, 30));
  assert.equal(signal.aborted, true);
});

test('exchange: network error, AbortError, HTTP errors and bad JSON', async () => {
  await assert.rejects(
    exchange(async () => { throw new TypeError('Network request failed'); }, 'u', { method: 'GET', headers: {} }, 100),
    (e) => e instanceof NetworkFailure && e.code === undefined,
  );
  await assert.rejects(
    exchange(async () => { throw Object.assign(new Error('x'), { name: 'AbortError' }); }, 'u', { method: 'GET', headers: {} }, 100),
    (e) => e.code === 'timeout',
  );
  const ok = await exchange(async () => ({ status: 200, ok: true, text: async () => '{"user":{"a":1}}' }), 'u', { method: 'GET', headers: {} }, 100);
  assert.deepEqual(ok, { status: 200, ok: true, data: { user: { a: 1 } } });
  const unauth = await exchange(async () => ({ status: 401, ok: false, text: async () => '{"detail":"Invalid session"}' }), 'u', { method: 'GET', headers: {} }, 100);
  assert.equal(unauth.status, 401); // returned, not thrown
  const html = await exchange(async () => ({ status: 502, ok: false, text: async () => '<html>Bad gateway</html>' }), 'u', { method: 'GET', headers: {} }, 100);
  assert.equal(html.data, null);
  const bodyFails = exchange(async () => ({ status: 200, ok: true, text: async () => { throw new Error('connection reset'); } }), 'u', { method: 'GET', headers: {} }, 100);
  await assert.rejects(bodyFails, NetworkFailure);
});

// ---- Splash screen -----------------------------------------------------------------

test('splash: hidden by the time limit even if nothing ever releases it (startup failure)', async () => {
  let hidden = 0;
  let timedOut = 0;
  createSplashGuard(() => { hidden += 1; }, 30, () => { timedOut += 1; });
  await sleep(80);
  assert.equal(hidden, 1);
  assert.equal(timedOut, 1);
});

test('splash: release hides immediately, exactly once, and cancels the timer', async () => {
  let hidden = 0;
  let timedOut = 0;
  const g = createSplashGuard(() => { hidden += 1; }, 30, () => { timedOut += 1; });
  g.release();
  g.release();
  await sleep(80);
  assert.equal(hidden, 1);
  assert.equal(timedOut, 0);
  assert.equal(g.isDone(), true);
});

test('splash: a hide() that throws or rejects does not break startup or leave an unhandled rejection', async () => {
  const a = createSplashGuard(() => { throw new Error('native module unavailable'); }, 10);
  const b = createSplashGuard(() => Promise.reject(new Error('already hidden')), 10);
  await sleep(60);
  assert.equal(a.isDone(), true);
  assert.equal(b.isDone(), true);
});

// ---- Foreground / background ------------------------------------------------------------

test('resumeAction: failed startup retries on foreground; fresh sessions are left alone', () => {
  const MIN5 = 5 * 60_000;
  assert.equal(resumeAction('background', null, 0, 'ready', true, MIN5), null);
  assert.equal(resumeAction('inactive', null, 0, 'ready', true, MIN5), null);
  assert.equal(resumeAction('active', 0, 1000, 'unreachable', false, MIN5), 'boot');
  assert.equal(resumeAction('active', 0, 1000, 'ready', true, MIN5), null); // quick switch
  assert.equal(resumeAction('active', 0, MIN5 + 1, 'ready', true, MIN5), 'refresh');
  assert.equal(resumeAction('active', 0, MIN5 + 1, 'ready', false, MIN5), null); // signed out: nothing to validate
  assert.equal(resumeAction('active', 0, MIN5 + 1, 'booting', true, MIN5), null); // boot already running
});

test('repeated foreground/background transitions run one bootstrap at a time', async () => {
  let running = 0;
  let maxConcurrent = 0;
  let runs = 0;
  const boot = createSingleFlight(async () => {
    runs += 1;
    running += 1;
    maxConcurrent = Math.max(maxConcurrent, running);
    await sleep(30);
    running -= 1;
    return runs;
  });
  const calls = [];
  for (let i = 0; i < 20; i++) calls.push(boot()); // 20 rapid foreground events while unreachable
  const results = await Promise.all(calls);
  assert.equal(runs, 1);
  assert.equal(maxConcurrent, 1);
  assert.ok(results.every((r) => r === 1));
  await boot(); // after it finished, a new run is allowed
  assert.equal(runs, 2);
});

test('single flight: a failing run does not wedge later runs', async () => {
  let n = 0;
  const f = createSingleFlight(async () => {
    n += 1;
    if (n === 1) throw new Error('boom');
    return n;
  });
  await assert.rejects(f(), /boom/);
  assert.equal(await f(), 2);
});

// ---- Nothing can leave the app loading forever ----------------------------------------

test('every combination of failures finishes with a result inside a bound', async () => {
  const hang = [false, true];
  for (const initHang of hang) {
    for (const tokenMode of ['none', 'ok', 'hang', 'throw']) {
      for (const meMode of ['ok', '401', 'net', '503', 'hang', 'throw']) {
        const deps = {
          initServer: initHang ? never : async () => {},
          isConfigured: () => true,
          loadToken: async () => {
            if (tokenMode === 'hang') return never();
            if (tokenMode === 'throw') throw new Error('x');
            return tokenMode === 'none' ? null : 'tok';
          },
          fetchMe: async () => {
            if (meMode === 'ok') return HOME_USER;
            if (meMode === '401') throw apiError(401);
            if (meMode === 'net') throw apiError(0, true);
            if (meMode === '503') throw apiError(503);
            if (meMode === 'throw') throw new Error('weird');
            return never();
          },
          clearToken: async () => {},
          sleep: async () => {},
          log: () => {},
        };
        const guard = sleep(1500).then(() => 'STUCK');
        const out = await Promise.race([bootstrapSession(deps, FAST), guard]);
        assert.notEqual(out, 'STUCK', `stuck: init=${initHang} token=${tokenMode} me=${meMode}`);
        assert.ok(['signed-in', 'signed-out', 'unreachable'].includes(out.kind));
        const status = out.kind === 'unreachable' ? 'unreachable' : 'ready';
        // ready states always have a destination from the root URL
        if (status === 'ready') assert.notEqual(routeFor(status, out.kind === 'signed-in' ? out.user : null, undefined), null);
      }
    }
  }
});

// ---- Diagnostics ----------------------------------------------------------------------

test('trace: timestamps, phase names, kept entries, last()', () => {
  let t = 1000;
  const lines = [];
  const trace = createTrace(() => t, (l) => lines.push(l), 3);
  trace.mark('app.init');
  t += 120;
  trace.mark('auth.me.start');
  t += 30;
  trace.mark('auth.me.end', { ok: true, ms: 30 });
  t += 5;
  trace.mark('startup.complete');
  assert.equal(lines[0], '[startup] +0ms app.init {}');
  assert.equal(lines[2], '[startup] +150ms auth.me.end {"ok":true,"ms":30}');
  assert.equal(trace.entries().length, 3); // ring buffer
  assert.equal(trace.last().phase, 'startup.complete');
});

test('trace never records tokens, passwords or keys; a broken sink cannot break startup', () => {
  const lines = [];
  const trace = createTrace(Date.now, (l) => lines.push(l));
  trace.mark('x', {
    token: 'SECRET1', sessionToken: 'SECRET2', password: 'SECRET3', Authorization: 'Bearer SECRET4',
    apiKey: 'SECRET5', api_key: 'SECRET6', supabase_service_role_secret: 'SECRET7', status: 401, ok: false,
  });
  const joined = lines.join('\n');
  assert.ok(!/SECRET/.test(joined), joined);
  assert.match(joined, /"status":401/);
  const bad = createTrace(Date.now, () => { throw new Error('sink down'); });
  assert.doesNotThrow(() => bad.mark('x'));
  assert.deepEqual(sanitizeFields({ nested: { a: 1 }, fn: () => 1, ok: true }), { ok: true });
});
