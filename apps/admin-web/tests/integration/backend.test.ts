// The BFF handlers against the real Vocabist FastAPI backend (CI job "e2e-api": PostgreSQL +
// PostgREST + API on 127.0.0.1:8000, after tests/e2e/api_e2e.py has registered its accounts).
// Never run against production: the base URL must be a local address.
//
//   VOCABIST_IT_API=http://127.0.0.1:8000 IT_ADMIN_EMAIL=… IT_ADMIN_PASSWORD=… \
//   IT_LEARNER_EMAIL=… IT_LEARNER_PASSWORD=… node --test tests/integration/backend.test.ts

import { test } from 'node:test';
import assert from 'node:assert/strict';

import { loadConfig } from '../../lib/server/config.ts';
import { newCsrfToken } from '../../lib/server/csrf.ts';
import { health, login, logout, proxy, session } from '../../lib/server/handlers.ts';
import { loginLimiter } from '../../lib/server/ratelimit.ts';

const API = process.env.VOCABIST_IT_API ?? '';
const local = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(API);
const ORIGIN = 'http://localhost:3000';
const skip = !local ? 'VOCABIST_IT_API not set to a local backend (runs in CI e2e-api only)' : false;

const cfg = local ? loadConfig({ VOCABIST_API_BASE_URL: API, ADMIN_WEB_ORIGIN: ORIGIN }) : null;

function req(path: string, method = 'GET', cookie = '', csrf = '', body?: unknown): Request {
  const h = new Headers({ origin: ORIGIN });
  if (cookie) h.set('cookie', cookie);
  if (csrf) h.set('x-vocabist-csrf', csrf);
  if (body !== undefined) h.set('content-type', 'application/json');
  return new Request(`${ORIGIN}${path}`, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) });
}

function cookieValue(r: Response, name: string): string {
  const c = r.headers.getSetCookie().find((x) => x.startsWith(`${name}=`));
  return c?.split(';')[0]?.slice(name.length + 1) ?? '';
}

async function signIn(email: string, password: string) {
  const csrf = newCsrfToken();
  const r = await login(req('/api/auth/login', 'POST', `${cfg!.cookies.csrf}=${csrf}`, csrf, { email, password }), { cfg: cfg! });
  return r;
}

test('full admin lifecycle against the real backend', { skip }, async () => {
  loginLimiter.reset('unknown');
  const r = await signIn(process.env.IT_ADMIN_EMAIL!, process.env.IT_ADMIN_PASSWORD!);
  assert.equal(r.status, 200, await r.clone().text());
  const token = cookieValue(r, cfg!.cookies.session);
  const csrf = cookieValue(r, cfg!.cookies.csrf);
  assert.match(token, /^[A-Za-z0-9_-]{43}$/);
  assert.ok(!(await r.text()).includes(token));
  const cookie = `${cfg!.cookies.session}=${token}; ${cfg!.cookies.csrf}=${csrf}`;

  const s = await session(req('/api/auth/session', 'GET', cookie), { cfg: cfg! });
  assert.equal(s.status, 200);
  assert.equal((await s.json()).is_admin, true);

  const dash = await proxy(req('/api/proxy/admin/dashboard', 'GET', cookie), ['admin', 'dashboard'], { cfg: cfg! });
  assert.equal(dash.status, 200);
  assert.equal(typeof (await dash.json()).vocabulary.total, 'number');

  for (const p of [['admin', 'vocabulary', 'review'], ['admin', 'scenarios'], ['admin', 'comparisons'], ['admin', 'providers', 'readiness'],
    ['admin', 'ai', 'usage'], ['admin', 'ai', 'models'], ['admin', 'ai', 'routing']]) {
    const res = await proxy(req(`/api/proxy/${p.join('/')}`, 'GET', cookie), p, { cfg: cfg! });
    assert.ok([200, 503].includes(res.status), `${p.join('/')}: ${res.status}`);   // 503: feature needs a migration on this stack
  }

  // a state change without the CSRF header never reaches the backend
  const noCsrf = await proxy(req('/api/proxy/admin/ai/models/x/toggle', 'POST', cookie, '', { enabled: true }), ['admin', 'ai', 'models', 'x', 'toggle'], { cfg: cfg! });
  assert.equal(noCsrf.status, 403);

  const h = await health(req('/api/health', 'GET', cookie), { cfg: cfg! });
  const hb = await h.json();
  assert.equal(h.status, 200);
  assert.equal(hb.liveness.ok, true);
  assert.equal(typeof hb.readiness.database, 'boolean');

  const out = await logout(req('/api/auth/logout', 'POST', cookie, csrf), { cfg: cfg! });
  assert.equal(out.status, 200);
  // the backend session is gone: the same token is refused by the backend now
  const after = await proxy(req('/api/proxy/admin/dashboard', 'GET', cookie), ['admin', 'dashboard'], { cfg: cfg! });
  assert.equal(after.status, 401);
  assert.equal((await after.json()).error, 'session_expired');
});

test('wrong password and non-admin accounts are refused', { skip }, async () => {
  loginLimiter.reset('unknown');
  const bad = await signIn(process.env.IT_ADMIN_EMAIL!, 'definitely-not-the-password');
  assert.equal(bad.status, 401);
  assert.equal(bad.headers.getSetCookie().filter((c) => c.includes('vx_session=')).length, 0);
  const learner = await signIn(process.env.IT_LEARNER_EMAIL!, process.env.IT_LEARNER_PASSWORD!);
  assert.equal(learner.status, 403);
  assert.equal((await learner.json()).error, 'not_admin');
  assert.equal(learner.headers.getSetCookie().filter((c) => c.includes('vx_session=')).length, 0);
  loginLimiter.reset('unknown');
});

test('a learner token cannot use the admin API through the proxy', { skip }, async () => {
  const r = await fetch(`${API}/api/auth/login`, { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ email: process.env.IT_LEARNER_EMAIL, password: process.env.IT_LEARNER_PASSWORD }) });
  const { token } = await r.json() as { token: string };
  const res = await proxy(req('/api/proxy/admin/dashboard', 'GET', `${cfg!.cookies.session}=${token}`), ['admin', 'dashboard'], { cfg: cfg! });
  assert.equal(res.status, 403);
  await fetch(`${API}/api/auth/logout`, { method: 'POST', headers: { authorization: `Bearer ${token}` } });
});
