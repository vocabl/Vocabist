// BFF security tests: login lifecycle, cookies, CSRF, proxy policy, session expiry, logout,
// health, config. Plain Node (node --test, TypeScript type stripping); no Next.js, no network.

import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ConfigError, loadConfig, type AdminConfig } from '../../lib/server/config.ts';
import { parseCookies, sessionToken } from '../../lib/server/cookies.ts';
import { newCsrfToken } from '../../lib/server/csrf.ts';
import { checkProxyPath } from '../../lib/server/proxy-policy.ts';
import { googleLogin, googleNonce, health, login, logout, proxy, session } from '../../lib/server/handlers.ts';
import { loginLimiter } from '../../lib/server/ratelimit.ts';
import { gate, safeNext } from '../../lib/server/gate.ts';
import { coopFor, cspFor } from '../../lib/server/headers.ts';
import nextConfig, { securityHeaders } from '../../next.config.ts';

const ORIGIN = 'https://vocabist-admin.vercel.app';
const API = 'https://api.example.test';
const TOKEN = 'T'.repeat(43);
const ADMIN_PW = 'correct horse';

function cfg(over: Record<string, string> = {}): AdminConfig {
  return loadConfig({ VOCABIST_API_BASE_URL: API, ADMIN_WEB_ORIGIN: ORIGIN, ...over });
}

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown };

/** A fake backend: admin@x has admin rights, user@x does not; sessions are tracked. */
function fakeBackend(opts: { down?: boolean; status500?: boolean; expireAll?: boolean } = {}) {
  const calls: Call[] = [];
  const sessions = new Map<string, string>();
  let n = 0;
  const reply = (status: number, body: unknown, extra: Record<string, string> = {}) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...extra } });
  const fetchImpl = async (url: string, init: RequestInit): Promise<Response> => {
    const headers = Object.fromEntries(new Headers(init.headers).entries());
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method: String(init.method), headers, body });
    if (opts.down) throw new TypeError('fetch failed');
    const path = new URL(url).pathname;
    const auth = headers.authorization?.replace(/^Bearer /, '');
    const who = auth ? sessions.get(auth) : undefined;
    if (path === '/healthz') return reply(200, { status: 'ok' });
    if (path === '/readyz') return reply(200, { status: 'ok', checks: { database: true, nvidia_configured: false, secret: 'x' } });
    if (path === '/api/auth/login') {
      const b = body as { email: string; password: string };
      if (b.email === 'locked@x') return reply(429, { detail: 'Too many sign-in attempts. Try again in 5 minutes.' }, { 'retry-after': '300' });
      if (b.password !== ADMIN_PW || !['admin@x', 'user@x'].includes(b.email)) return reply(401, { detail: 'Invalid email or password' });
      n += 1;
      const t = `${b.email[0]}${String(n).padStart(42, 'k')}`;
      sessions.set(t, b.email);
      return reply(200, { token: t, user: { email: b.email } });
    }
    if (!who || opts.expireAll) return reply(401, { detail: 'Invalid session' });
    if (path === '/api/auth/logout') {
      sessions.delete(auth!);
      return reply(200, { ok: true });
    }
    if (path === '/api/admin/me') return reply(200, { is_admin: who === 'admin@x', email: who });
    if (who !== 'admin@x') return reply(403, { detail: 'Admin access required' });
    if (opts.status500) return reply(500, { detail: 'Traceback: secret stuff' });
    if (path === '/api/admin/dashboard') return reply(200, { vocabulary: { total: 3 } }, { 'set-cookie': 'backend=1', server: 'uvicorn' });
    if (path === '/api/admin/vocabulary/w1/publish') return reply(200, { published: true, echo: body });
    return reply(404, { detail: 'Not Found' });
  };
  return { calls, sessions, fetchImpl };
}

function req(path: string, init: { method?: string; body?: unknown; cookie?: string; origin?: string | null; csrf?: string | null; headers?: Record<string, string> } = {}): Request {
  const h = new Headers(init.headers ?? {});
  if (init.origin !== null) h.set('origin', init.origin ?? ORIGIN);
  if (init.cookie) h.set('cookie', init.cookie);
  if (init.csrf) h.set('x-vocabist-csrf', init.csrf);
  let body: string | undefined;
  if (init.body !== undefined) {
    body = typeof init.body === 'string' ? init.body : JSON.stringify(init.body);
    h.set('content-type', 'application/json');
  }
  return new Request(`${ORIGIN}${path}`, { method: init.method ?? 'GET', headers: h, body });
}

function setCookies(r: Response): string[] {
  return r.headers.getSetCookie();
}

async function signIn(c: AdminConfig, fb: ReturnType<typeof fakeBackend>, email = 'admin@x', password = ADMIN_PW) {
  const csrf = newCsrfToken();
  const r = await login(req('/api/auth/login', { method: 'POST', body: { email, password }, cookie: `${c.cookies.csrf}=${csrf}`, csrf }),
    { cfg: c, fetchImpl: fb.fetchImpl });
  return { r, csrf };
}

function cookieValue(r: Response, name: string): string | undefined {
  const c = setCookies(r).find((x) => x.startsWith(`${name}=`));
  return c?.split(';')[0]?.slice(name.length + 1);
}

// ------------------------------------------------------------------ login
test('login success: session cookie is HttpOnly, Secure, SameSite=Strict, __Host-; token never in the body', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb);
  assert.equal(r.status, 200);
  const text = await r.text();
  assert.deepEqual(JSON.parse(text), { ok: true, email: 'admin@x' });
  const sess = setCookies(r).find((x) => x.startsWith('__Host-vx_session='));
  assert.ok(sess);
  for (const flag of ['HttpOnly', 'Secure', 'SameSite=Strict', 'Path=/', 'Max-Age=28800']) assert.ok(sess!.includes(flag), flag);
  assert.ok(!/Domain=/i.test(sess!));
  const token = cookieValue(r, '__Host-vx_session')!;
  assert.ok(!text.includes(token));                                      // not visible to JavaScript
  assert.equal(r.headers.get('cache-control'), 'no-store');
  const csrf = setCookies(r).find((x) => x.startsWith('__Host-vx_csrf='))!;
  assert.ok(!csrf.includes('HttpOnly') && csrf.includes('SameSite=Strict') && csrf.includes('Secure'));
  // the admin check used the new token, server-side
  assert.equal(fb.calls[1]!.url, `${API}/api/admin/me`);
  assert.equal(fb.calls[1]!.headers.authorization, `Bearer ${token}`);
});

test('login failure: wrong password is 401 with a generic message and no cookie', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb, 'admin@x', 'wrong');
  assert.equal(r.status, 401);
  assert.equal((await r.json()).message, 'Invalid email or password.');
  assert.ok(!setCookies(r).some((x) => x.includes('vx_session=') && !x.includes('Max-Age=0')));
});

test('non-admin account is rejected and its new backend session is revoked', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb, 'user@x');
  assert.equal(r.status, 403);
  assert.equal((await r.json()).error, 'not_admin');
  assert.equal(setCookies(r).filter((x) => x.includes('vx_session=')).length, 0);
  assert.equal(fb.calls.at(-1)!.url, `${API}/api/auth/logout`);
  assert.equal(fb.sessions.size, 0);                                     // nothing left behind
});

test('backend rate limit is passed on with Retry-After; local limiter stops repeated failures', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb, 'locked@x');
  assert.equal(r.status, 429);
  assert.equal(r.headers.get('retry-after'), '300');
  for (let i = 0; i < 20; i += 1) await signIn(c, fb, 'admin@x', 'wrong');
  const before = fb.calls.length;
  const { r: blocked } = await signIn(c, fb);
  assert.equal(blocked.status, 429);
  assert.equal(fb.calls.length, before);                                 // not even sent to the backend
  loginLimiter.reset('unknown');
});

test('login requires a matching CSRF token and an allowed Origin (no login CSRF)', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const csrf = newCsrfToken();
  const body = { email: 'admin@x', password: ADMIN_PW };
  const cases = [
    req('/api/auth/login', { method: 'POST', body, cookie: `${c.cookies.csrf}=${csrf}`, csrf: newCsrfToken() }),   // mismatch
    req('/api/auth/login', { method: 'POST', body, cookie: `${c.cookies.csrf}=${csrf}` }),                         // no header
    req('/api/auth/login', { method: 'POST', body, cookie: `${c.cookies.csrf}=${csrf}`, csrf, origin: 'https://evil.example' }),
    req('/api/auth/login', { method: 'POST', body, cookie: `${c.cookies.csrf}=${csrf}`, csrf, origin: null }),      // no Origin, no Sec-Fetch-Site
  ];
  for (const r of cases) {
    const res = await login(r, { cfg: c, fetchImpl: fb.fetchImpl });
    assert.equal(res.status, 403);
  }
  assert.equal(fb.calls.length, 0);
  const sameOrigin = req('/api/auth/login', { method: 'POST', body, cookie: `${c.cookies.csrf}=${csrf}`, csrf, origin: null,
    headers: { 'sec-fetch-site': 'same-origin' } });
  assert.equal((await login(sameOrigin, { cfg: c, fetchImpl: fb.fetchImpl })).status, 200);
});

test('login validates input and survives a backend outage with a safe message', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const csrf = newCsrfToken();
  const r = await login(req('/api/auth/login', { method: 'POST', body: '{not json', cookie: `${c.cookies.csrf}=${csrf}`, csrf }),
    { cfg: c, fetchImpl: fakeBackend().fetchImpl });
  assert.equal(r.status, 400);
  const { r: down } = await signIn(c, fakeBackend({ down: true }));
  assert.equal(down.status, 502);
  assert.match((await down.json()).message, /could not be reached/);
});

// ------------------------------------------------------------------ proxy
test('proxy: admin request carries the token server-side; backend headers are not passed on', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb);
  const token = cookieValue(r, c.cookies.session)!;
  const res = await proxy(req('/api/proxy/admin/dashboard?x=1', { cookie: `${c.cookies.session}=${token}` }), ['admin', 'dashboard'],
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { vocabulary: { total: 3 } });
  const call = fb.calls.at(-1)!;
  assert.equal(call.url, `${API}/api/admin/dashboard?x=1`);
  assert.equal(call.headers.authorization, `Bearer ${token}`);
  assert.equal(call.headers.cookie, undefined);                          // browser cookies never forwarded
  assert.equal(res.headers.get('set-cookie'), null);
  assert.equal(res.headers.get('server'), null);
});

test('proxy: only /api/admin/* is reachable', async () => {
  for (const s of [['auth', 'login'], ['admin'], ['admin', '..', 'auth', 'me'], ['words'], ['admin', 'a/b'], ['admin', '%2e%2e'],
    ['admin', 'x y'], ['Admin', 'me']]) {
    assert.equal(checkProxyPath(s).ok, false, s.join('/'));
  }
  assert.deepEqual(checkProxyPath(['admin', 'vocabulary', 'w-1']), { ok: true, path: 'admin/vocabulary/w-1' });
  const c = cfg();
  const fb = fakeBackend();
  const res = await proxy(req('/api/proxy/auth/logout', { method: 'GET', cookie: `${c.cookies.session}=${TOKEN}` }), ['auth', 'logout'],
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(res.status, 404);
  const del = await proxy(req('/api/proxy/admin/dashboard', { method: 'DELETE', cookie: `${c.cookies.session}=${TOKEN}` }), ['admin', 'dashboard'],
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(del.status, 405);
  assert.equal(fb.calls.length, 0);
});

test('proxy: unauthenticated and non-admin requests are rejected', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const anon = await proxy(req('/api/proxy/admin/dashboard'), ['admin', 'dashboard'], { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(anon.status, 401);
  assert.equal(fb.calls.length, 0);
  // a learner's token obtained elsewhere: the backend says 403 on every admin route
  const learner = await login(req('/api/auth/login'), { cfg: c, fetchImpl: fb.fetchImpl });   // refused (CSRF): no token
  assert.equal(learner.status, 403);
  fb.sessions.set('u'.repeat(43), 'user@x');
  const res = await proxy(req('/api/proxy/admin/dashboard', { cookie: `${c.cookies.session}=${'u'.repeat(43)}` }), ['admin', 'dashboard'],
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(res.status, 403);
  assert.equal((await res.json()).error, 'forbidden');
});

test('proxy: state-changing requests need Origin + CSRF token; the body is forwarded as JSON', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r, csrf } = await signIn(c, fb);
  const token = cookieValue(r, c.cookies.session)!;
  const fresh = cookieValue(r, c.cookies.csrf)!;                         // rotated at login
  assert.notEqual(fresh, csrf);
  const cookie = `${c.cookies.session}=${token}; ${c.cookies.csrf}=${fresh}`;
  const path = ['admin', 'vocabulary', 'w1', 'publish'];
  const before = fb.calls.length;
  for (const bad of [req('/x', { method: 'POST', body: { reviewed: true }, cookie }),
    req('/x', { method: 'POST', body: { reviewed: true }, cookie, csrf: fresh, origin: 'https://evil.example' }),
    req('/x', { method: 'POST', body: { reviewed: true }, cookie, csrf: newCsrfToken() })]) {
    assert.equal((await proxy(bad, path, { cfg: c, fetchImpl: fb.fetchImpl })).status, 403);
  }
  assert.equal(fb.calls.length, before);
  const ok = await proxy(req('/x', { method: 'POST', body: { reviewed: true }, cookie, csrf: fresh }), path, { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(ok.status, 200);
  assert.deepEqual(await ok.json(), { published: true, echo: { reviewed: true } });
  const tooBig = await proxy(req('/x', { method: 'POST', body: 'x'.repeat(1024 * 1024 + 10), cookie, csrf: fresh }), path,
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(tooBig.status, 413);
  const form = new Request(`${ORIGIN}/x`, { method: 'POST', body: 'a=1',
    headers: { origin: ORIGIN, cookie, 'x-vocabist-csrf': fresh, 'content-type': 'application/x-www-form-urlencoded' } });
  assert.equal((await proxy(form, path, { cfg: c, fetchImpl: fb.fetchImpl })).status, 415);
});

test('session expiry: a backend 401 clears the cookie and reports session_expired', async () => {
  const c = cfg();
  const fb = fakeBackend({ expireAll: true });
  const res = await proxy(req('/api/proxy/admin/dashboard', { cookie: `${c.cookies.session}=${TOKEN}` }), ['admin', 'dashboard'],
    { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(res.status, 401);
  assert.equal((await res.json()).error, 'session_expired');
  assert.ok(setCookies(res).some((x) => x.startsWith(`${c.cookies.session}=;`) && x.includes('Max-Age=0')));
  const s = await session(req('/api/auth/session', { cookie: `${c.cookies.session}=${TOKEN}` }), { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(s.status, 401);
  assert.equal((await s.json()).reason, 'expired');
});

test('backend 5xx details are not passed to the browser', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb);
  const token = cookieValue(r, c.cookies.session)!;
  const broken = fakeBackend({ status500: true });
  broken.sessions.set(token, 'admin@x');
  const res = await proxy(req('/api/proxy/admin/dashboard', { cookie: `${c.cookies.session}=${token}` }), ['admin', 'dashboard'],
    { cfg: c, fetchImpl: broken.fetchImpl });
  assert.equal(res.status, 502);
  assert.ok(!(await res.text()).includes('Traceback'));
});

// ------------------------------------------------------------------ logout
test('logout revokes the backend session and clears the cookie; needs CSRF', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const { r } = await signIn(c, fb);
  const token = cookieValue(r, c.cookies.session)!;
  const csrf = cookieValue(r, c.cookies.csrf)!;
  const cookie = `${c.cookies.session}=${token}; ${c.cookies.csrf}=${csrf}`;
  assert.equal((await logout(req('/api/auth/logout', { method: 'POST', cookie }), { cfg: c, fetchImpl: fb.fetchImpl })).status, 403);
  assert.equal(fb.sessions.size, 1);
  const out = await logout(req('/api/auth/logout', { method: 'POST', cookie, csrf }), { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(out.status, 200);
  assert.equal(fb.sessions.size, 0);                                     // revoked on the backend
  assert.ok(setCookies(out).some((x) => x.startsWith(`${c.cookies.session}=;`) && x.includes('Max-Age=0')));
  // the old token no longer works
  const after = await proxy(req('/api/proxy/admin/dashboard', { cookie }), ['admin', 'dashboard'], { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(after.status, 401);
  // logout still clears the cookie when the backend is down
  const down = await logout(req('/api/auth/logout', { method: 'POST', cookie, csrf }), { cfg: c, fetchImpl: fakeBackend({ down: true }).fetchImpl });
  assert.equal(down.status, 200);
});

// ------------------------------------------------------------------ health
test('health: admin only; booleans from readiness, never other fields', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  assert.equal((await health(req('/api/health'), { cfg: c, fetchImpl: fb.fetchImpl })).status, 401);
  const { r } = await signIn(c, fb);
  const token = cookieValue(r, c.cookies.session)!;
  const res = await health(req('/api/health', { cookie: `${c.cookies.session}=${token}` }), { cfg: c, fetchImpl: fb.fetchImpl });
  const body = await res.json();
  assert.equal(res.status, 200);
  assert.equal(body.readiness.database, true);
  assert.equal(body.readiness.nvidia_configured, false);
  assert.ok(!JSON.stringify(body).includes('secret'));
  assert.equal(fb.calls.filter((x) => x.url === `${API}/readyz`)[0]!.headers.authorization, undefined);   // public probe: no token
});

// ------------------------------------------------------------------ config, cookies, gate, headers
test('config: https backend required, credentials and paths refused, Vercel hosts allowed', () => {
  assert.throws(() => loadConfig({}), ConfigError);
  assert.throws(() => loadConfig({ VOCABIST_API_BASE_URL: 'http://api.example.test', ADMIN_WEB_ORIGIN: ORIGIN }), /https/);
  assert.throws(() => loadConfig({ VOCABIST_API_BASE_URL: 'https://u:p@api.example.test', ADMIN_WEB_ORIGIN: ORIGIN }), /credentials/);
  assert.throws(() => loadConfig({ VOCABIST_API_BASE_URL: 'https://api.example.test/api', ADMIN_WEB_ORIGIN: ORIGIN }), /origin only/);
  assert.throws(() => loadConfig({ VOCABIST_API_BASE_URL: API }), /ADMIN_WEB_ORIGIN/);
  assert.throws(() => loadConfig({ VOCABIST_API_BASE_URL: API, ADMIN_WEB_ORIGIN: ORIGIN, ADMIN_SESSION_MAX_AGE_MINUTES: '5' }), /between/);
  const v = loadConfig({ VOCABIST_API_BASE_URL: `${API}/`, VERCEL_URL: 'vocabist-admin-abc123.vercel.app' });
  assert.equal(v.apiBase, API);
  assert.ok(v.allowedOrigins.has('https://vocabist-admin-abc123.vercel.app'));
  assert.equal(v.cookies.session, '__Host-vx_session');
  const local = loadConfig({ VOCABIST_API_BASE_URL: 'http://127.0.0.1:8000', ADMIN_WEB_ORIGIN: 'http://localhost:3000' });
  assert.equal(local.secureCookies, false);
  assert.equal(local.cookies.session, 'vx_session');
});

test('cookies: malformed tokens are ignored; first value wins', () => {
  const c = cfg();
  assert.equal(sessionToken(c, req('/', { cookie: `${c.cookies.session}=bad token` })), null);
  assert.equal(sessionToken(c, req('/', { cookie: `${c.cookies.session}=${TOKEN}; ${c.cookies.session}=${'X'.repeat(43)}` })), TOKEN);
  assert.equal(parseCookies('a=1; b=%E0%A4%A').get('b'), undefined);
});

test('gate: protected pages need a session cookie; next= is never an open redirect', () => {
  const c = cfg();
  const g = gate(c, new Request(`${ORIGIN}/users?x=1`));
  assert.deepEqual(g, { kind: 'redirect', location: '/login?next=%2Fusers%3Fx%3D1', setCsrf: true });
  assert.equal(gate(c, new Request(`${ORIGIN}/login`)).kind, 'next');
  assert.equal(gate(c, new Request(`${ORIGIN}/`, { headers: { cookie: `${c.cookies.session}=${TOKEN}; ${c.cookies.csrf}=${newCsrfToken()}` } })).kind, 'next');
  for (const bad of ['//evil.example', 'https://evil.example', '/\\evil.example', '/login', 'javascript:alert(1)', `/${'a'.repeat(400)}`]) {
    assert.equal(safeNext(bad), '/', bad);
  }
  assert.equal(safeNext('/vocabulary?status=REVIEW'), '/vocabulary?status=REVIEW');
});

test('security headers and CSP', async () => {
  const csp = cspFor('abc', false);
  assert.match(csp, /script-src 'self' 'nonce-abc' 'strict-dynamic'/);
  assert.match(csp, /frame-ancestors 'none'/);
  assert.match(csp, /connect-src 'self'(;|$)/);
  assert.doesNotMatch(csp, /unsafe-eval/);
  const h = Object.fromEntries(securityHeaders(true).map((x) => [x.key, x.value]));
  assert.equal(h['X-Frame-Options'], 'DENY');
  assert.match(h['Strict-Transport-Security']!, /max-age=/);
  assert.equal(securityHeaders(false).some((x) => x.key === 'Strict-Transport-Security'), false);   // no HSTS on localhost
  const routes = await nextConfig.headers!();
  assert.equal(routes[0]!.source, '/:path*');
  assert.equal(nextConfig.poweredByHeader, false);
});

// ------------------------------------------------------------------ Admin 2.0
test('proxy: coded 403 refusals (permission, step-up) reach the page with their code; plain 403 stays forbidden', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const inner = fb.fetchImpl;
  const fetchImpl = async (url: string, init: RequestInit): Promise<Response> => {
    const path = new URL(url).pathname;
    const j = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    if (path === '/api/admin/entitlements/grant') {
      return j(403, { detail: { code: 'step_up_required', message: 'Confirm your identity to continue.', permission: 'entitlements.grant' } });
    }
    if (path === '/api/admin/flags') return j(403, { detail: { code: 'Bad Code!<script>', message: 'x'.repeat(900) } });
    return inner(url, init);
  };
  const { r, csrf } = await signIn(c, { ...fb, fetchImpl });
  const token = cookieValue(r, c.cookies.session)!;
  const cookie = `${c.cookies.session}=${token}; ${c.cookies.csrf}=${csrf}`;
  const res = await proxy(req('/api/proxy/admin/entitlements/grant', { method: 'POST', body: { user_id: 'u' }, cookie, csrf }),
    ['admin', 'entitlements', 'grant'], { cfg: c, fetchImpl });
  assert.equal(res.status, 403);
  assert.deepEqual(await res.json(), { error: 'step_up_required', code: 'step_up_required',
    message: 'Confirm your identity to continue.', permission: 'entitlements.grant' });
  assert.equal(res.headers.get('set-cookie'), null);                  // a refusal never signs the admin out
  const odd = await proxy(req('/api/proxy/admin/flags', { cookie }), ['admin', 'flags'], { cfg: c, fetchImpl });
  const body = await odd.json() as { code: string; message: string };
  assert.equal(body.code, 'forbidden_action');                         // an unexpected code is not echoed
  assert.ok(body.message.length <= 300);
});

test('session: an admin past the 12-hour admin limit is treated as expired', async () => {
  loginLimiter.reset('unknown');
  const c = cfg();
  const fb = fakeBackend();
  const inner = fb.fetchImpl;
  let active = true;
  const fetchImpl = async (url: string, init: RequestInit): Promise<Response> => {
    if (new URL(url).pathname === '/api/admin/me') {
      const res = await inner(url, init);
      const data = await res.json() as Record<string, unknown>;
      if (data.is_admin) {
        Object.assign(data, { admin_session_active: active, roles: ['support'], permissions: ['users.read'],
          step_up_methods: ['password'], configuration_problems: [] });
      }
      return new Response(JSON.stringify(data), { status: res.status, headers: { 'content-type': 'application/json' } });
    }
    return inner(url, init);
  };
  const { r } = await signIn(c, { ...fb, fetchImpl });
  assert.equal(r.status, 200);
  const token = cookieValue(r, c.cookies.session)!;
  const ok = await session(req('/api/auth/session', { cookie: `${c.cookies.session}=${token}` }), { cfg: c, fetchImpl });
  assert.equal(ok.status, 200);
  active = false;
  const exp = await session(req('/api/auth/session', { cookie: `${c.cookies.session}=${token}` }), { cfg: c, fetchImpl });
  assert.equal(exp.status, 401);
  assert.equal((await exp.json() as { reason: string }).reason, 'expired');
});

// ------------------------------------------------------------------ Google sign-in (Google-only administrators)
const GID = '123456789012-abcdefghij0123456789.apps.googleusercontent.com';

test('config: a Google client id is optional and validated; CSP and COOP open for Google only when set', () => {
  assert.equal(cfg().googleClientId, null);
  assert.equal(cfg({ ADMIN_WEB_GOOGLE_CLIENT_ID: GID }).googleClientId, GID);
  assert.throws(() => cfg({ ADMIN_WEB_GOOGLE_CLIENT_ID: 'https://evil.example/x' }), /ADMIN_WEB_GOOGLE_CLIENT_ID/);
  const off = cspFor('abc', false);
  assert.doesNotMatch(off, /accounts\.google\.com/);
  assert.match(off, /frame-src 'none'/);
  const on = cspFor('abc', false, true);
  assert.match(on, /script-src 'self' 'nonce-abc' 'strict-dynamic' https:\/\/accounts\.google\.com\/gsi\/client/);
  assert.match(on, /frame-src https:\/\/accounts\.google\.com\/gsi\//);
  assert.match(on, /connect-src 'self' https:\/\/accounts\.google\.com\/gsi\/(;|$)/);
  assert.doesNotMatch(on, /unsafe-eval/);
  assert.equal(coopFor(false), 'same-origin');
  assert.equal(coopFor(true), 'same-origin-allow-popups');
});

function googleBackend(answer: 'admin' | 'refused' | 'down') {
  const calls: { path: string; body: unknown; auth?: string }[] = [];
  const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  const fetchImpl = async (url: string, init: RequestInit): Promise<Response> => {
    const path = new URL(url).pathname;
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path, body, auth: new Headers(init.headers).get('authorization') ?? undefined });
    if (path === '/api/auth/google/admin') {
      if (answer === 'down') return reply(503, { detail: { code: 'google_unavailable' } });
      if (answer === 'refused') return reply(403, { detail: { code: 'not_admin', message: 'no' } });
      return reply(200, { token: 'G'.repeat(43), user: { user_id: 'u_google' } });
    }
    if (path === '/api/admin/me') return reply(200, { is_admin: true, email: 'g@x' });
    return reply(404, {});
  };
  return { calls, fetchImpl };
}

test('google: the nonce is HttpOnly, single-use, needs CSRF, and the credential is exchanged server-side', async () => {
  loginLimiter.reset('unknown');
  const c = cfg({ ADMIN_WEB_GOOGLE_CLIENT_ID: GID });
  const csrf = newCsrfToken();
  const base = `${c.cookies.csrf}=${csrf}`;
  assert.equal((await googleNonce(req('/api/auth/google/nonce', { method: 'POST', body: {}, cookie: base }), { cfg: c })).status, 403);
  const n = await googleNonce(req('/api/auth/google/nonce', { method: 'POST', body: {}, cookie: base, csrf }), { cfg: c });
  assert.equal(n.status, 200);
  const { nonce } = await n.json() as { nonce: string };
  const nc = setCookies(n).find((x) => x.startsWith('__Host-vx_gnonce='))!;
  for (const flag of ['HttpOnly', 'Secure', 'SameSite=Strict', 'Max-Age=600']) assert.ok(nc.includes(flag), flag);
  assert.equal(cookieValue(n, '__Host-vx_gnonce'), nonce);
  const fb = googleBackend('admin');
  const r = await googleLogin(req('/api/auth/google', { method: 'POST', body: { credential: 'x'.repeat(40) },
    cookie: `${base}; __Host-vx_gnonce=${nonce}`, csrf }), { cfg: c, fetchImpl: fb.fetchImpl });
  assert.equal(r.status, 200);
  assert.deepEqual(fb.calls[0], { path: '/api/auth/google/admin', body: { id_token: 'x'.repeat(40), nonce }, auth: undefined });
  assert.equal(fb.calls[1]!.auth, `Bearer ${'G'.repeat(43)}`);                          // then the admin check
  assert.ok(setCookies(r).some((x) => x.startsWith('__Host-vx_session=G')));
  assert.ok(setCookies(r).some((x) => x.startsWith('__Host-vx_gnonce=;') && x.includes('Max-Age=0')));   // used once
  assert.ok(!(await r.text()).includes('G'.repeat(43)));
});

test('google: no nonce cookie, a refused account, a backend outage or no client id never sign in', async () => {
  loginLimiter.reset('unknown');
  const c = cfg({ ADMIN_WEB_GOOGLE_CLIENT_ID: GID });
  const csrf = newCsrfToken();
  const base = `${c.cookies.csrf}=${csrf}`;
  const nonce = newCsrfToken();
  const call = (fb: ReturnType<typeof googleBackend>, cookie: string, cc = c) => googleLogin(req('/api/auth/google', {
    method: 'POST', body: { credential: 'x'.repeat(40) }, cookie, csrf }), { cfg: cc, fetchImpl: fb.fetchImpl });
  const none = googleBackend('admin');
  const r1 = await call(none, base);
  assert.equal(r1.status, 400);
  assert.equal(none.calls.length, 0);                                                   // nothing reached the backend
  const refused = await call(googleBackend('refused'), `${base}; __Host-vx_gnonce=${nonce}`);
  assert.equal(refused.status, 403);
  assert.equal((await refused.json()).error, 'not_admin');
  assert.ok(!setCookies(refused).some((x) => x.startsWith('__Host-vx_session=') && !x.includes('Max-Age=0')));
  const down = await call(googleBackend('down'), `${base}; __Host-vx_gnonce=${nonce}`);
  assert.equal(down.status, 502);
  const off = await call(googleBackend('admin'), `${base}; __Host-vx_gnonce=${nonce}`, cfg());
  assert.equal(off.status, 404);
  loginLimiter.reset('unknown');
});
