// Same-origin backend-for-frontend (BFF) handlers. Standard Request -> Response only, so they are
// tested without Next.js (tests/unit/handlers.test.ts). app/api/**/route.ts re-export these.
//
// Lifecycle: POST /api/auth/login -> backend /api/auth/login (token) -> backend /api/admin/me with
// that token -> only an administrator gets the HttpOnly session cookie; a non-administrator's
// fresh backend session is revoked at once. Every later request carries the cookie; the proxy
// adds `Authorization: Bearer` server-side and the backend re-checks admin rights each time.

import { config as defaultConfig, ConfigError, type AdminConfig } from './config.ts';
import { clearSessionCookie, csrfCookie, parseCookies, serializeCookie, sessionCookie, sessionToken } from './cookies.ts';
import { checkMutation, isSafeMethod, newCsrfToken } from './csrf.ts';
import { backend, BackendUnavailable, detailText, type BackendCall } from './backend.ts';
import { checkProxyPath, checkQuery, MAX_BODY_BYTES, PROXY_METHODS } from './proxy-policy.ts';
import { clientKey, loginLimiter } from './ratelimit.ts';

export type Deps = { cfg?: AdminConfig; fetchImpl?: BackendCall['fetchImpl']; now?: () => number };

const NO_STORE = { 'Cache-Control': 'no-store', 'Content-Type': 'application/json; charset=utf-8' };

export function json(status: number, body: unknown, cookies: string[] = [], extra: Record<string, string> = {}): Response {
  const headers = new Headers({ ...NO_STORE, ...extra });
  for (const c of cookies) headers.append('Set-Cookie', c);
  return new Response(JSON.stringify(body), { status, headers });
}

function cfgOf(d: Deps): AdminConfig {
  return d.cfg ?? defaultConfig();
}

function misconfigured(): Response {
  // the message names the setting, never a value
  return json(500, { error: 'server_misconfigured', message: 'The admin site is not configured. See docs/ADMIN_WEB_DEPLOYMENT.md.' });
}

function unavailable(e: BackendUnavailable): Response {
  return json(502, { error: 'backend_unavailable', message: e.reason === 'timeout'
    ? 'The Vocabist API did not answer in time. Try again.'
    : 'The Vocabist API could not be reached. Try again.' });
}

async function wrap(fn: () => Promise<Response>): Promise<Response> {
  try {
    return await fn();
  } catch (e) {
    if (e instanceof ConfigError) return misconfigured();
    if (e instanceof BackendUnavailable) return unavailable(e);
    return json(500, { error: 'internal_error', message: 'Something went wrong. Try again.' });
  }
}

async function readJson(req: Request, limit: number): Promise<unknown | undefined> {
  const len = Number(req.headers.get('content-length') ?? '0');
  if (len > limit) throw new RangeError('too large');
  const text = await req.text();
  if (text.length > limit) throw new RangeError('too large');
  if (!text) return undefined;
  return JSON.parse(text);
}

// ------------------------------------------------------------------ login
type AdminMe = {
  is_admin?: boolean; email?: string; roles?: unknown; permissions?: unknown; step_up_methods?: unknown;
  admin_session_active?: boolean; session_expires_at?: unknown; configuration_problems?: unknown;
};

/** Admin 2.0 identity the pages need (from GET /api/admin/me). Strings only; never a token. */
export type AdminIdentity = {
  email: string; roles: string[]; permissions: string[]; stepUpMethods: string[];
  sessionExpiresAt: string | null; configurationProblems: string[];
};

function strings(v: unknown, max = 200): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string' && x.length <= 500).slice(0, max) : [];
}

export function identityOf(info: AdminMe): AdminIdentity {
  return {
    email: String(info.email ?? ''),
    roles: strings(info.roles, 16),
    permissions: strings(info.permissions),
    stepUpMethods: strings(info.step_up_methods, 4),
    sessionExpiresAt: typeof info.session_expires_at === 'string' ? info.session_expires_at : null,
    configurationProblems: strings(info.configuration_problems, 20),
  };
}

export async function login(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    const bad = checkMutation(cfg, req);
    if (bad) return json(403, { error: bad, message: 'This request was refused. Reload the page and try again.' });

    const key = clientKey(req);
    const now = d.now?.() ?? Date.now();
    const wait = loginLimiter.retryAfter(key, now);
    if (wait !== null) {
      return json(429, { error: 'rate_limited', message: 'Too many sign-in attempts. Try again later.' }, [],
        { 'Retry-After': String(wait) });
    }

    let body: unknown;
    try {
      body = await readJson(req, 4096);
    } catch {
      return json(400, { error: 'invalid_request', message: 'Enter your email and password.' });
    }
    const b = (body ?? {}) as { email?: unknown; password?: unknown };
    const email = typeof b.email === 'string' ? b.email.trim().toLowerCase() : '';
    const password = typeof b.password === 'string' ? b.password : '';
    if (!email || email.length > 254 || !email.includes('@') || !password || password.length > 1024) {
      return json(400, { error: 'invalid_request', message: 'Enter your email and password.' });
    }

    const r = await backend(cfg, { method: 'POST', path: 'auth/login', body: { email, password }, fetchImpl: d.fetchImpl });
    if (r.status === 429) {
      return json(429, { error: 'rate_limited', message: detailText(r.data) ?? 'Too many sign-in attempts. Try again later.' },
        [], r.retryAfter ? { 'Retry-After': r.retryAfter } : {});
    }
    if (r.status === 401 || r.status === 422) {
      loginLimiter.hit(key, now);
      return json(401, { error: 'invalid_credentials', message: 'Invalid email or password.' });
    }
    const token = (r.data as { token?: unknown } | null)?.token;
    if (r.status !== 200 || typeof token !== 'string' || !/^[A-Za-z0-9_-]{20,200}$/.test(token)) {
      return json(502, { error: 'backend_unavailable', message: 'Sign-in failed. Try again.' });
    }

    return finishLogin(cfg, token, d, key, now, email);
  });
}

/** After the backend issued a session: only an administrator (GET /api/admin/me) gets the cookie. */
async function finishLogin(cfg: AdminConfig, token: string, d: Deps, key: string, now: number, email: string,
  extraCookies: string[] = []): Promise<Response> {
  const me = await backend(cfg, { path: 'admin/me', token, fetchImpl: d.fetchImpl });
  const info = (me.data ?? {}) as AdminMe;
  if (me.status !== 200 || info.is_admin !== true) {
    // not an administrator: end the backend session created a moment ago
    await backend(cfg, { method: 'POST', path: 'auth/logout', token, fetchImpl: d.fetchImpl }).catch(() => null);
    loginLimiter.hit(key, now);
    return json(403, { error: 'not_admin', message: 'This account does not have administrator access.' }, extraCookies);
  }
  loginLimiter.reset(key);
  return json(200, { ok: true, email: info.email ?? email },
    [...extraCookies, sessionCookie(cfg, token), csrfCookie(cfg, newCsrfToken())]);
}

// ------------------------------------------------------------------ Google sign-in (Google-only administrators)
/** A one-time nonce for Google sign-in, kept in an HttpOnly cookie for 10 minutes. The ID token Google returns
 *  must carry it, so a token obtained for another site or browser is refused. */
export async function googleNonce(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    if (!cfg.googleClientId) return json(404, { error: 'google_unconfigured', message: 'Google sign-in is not configured.' });
    const bad = checkMutation(cfg, req);
    if (bad) return json(403, { error: bad, message: 'This request was refused. Reload the page and try again.' });
    const nonce = newCsrfToken();
    return json(200, { nonce, expires_in: GOOGLE_NONCE_SECONDS }, [googleNonceCookie(cfg, nonce)]);
  });
}

export const GOOGLE_NONCE_SECONDS = 600;

function googleNonceCookie(cfg: AdminConfig, value: string): string {
  return serializeCookie(cfg.cookies.googleNonce, value, {
    httpOnly: true, maxAge: value ? GOOGLE_NONCE_SECONDS : 0, secure: cfg.secureCookies });
}

export async function googleLogin(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    if (!cfg.googleClientId) return json(404, { error: 'google_unconfigured', message: 'Google sign-in is not configured.' });
    const bad = checkMutation(cfg, req);
    if (bad) return json(403, { error: bad, message: 'This request was refused. Reload the page and try again.' });
    const key = clientKey(req);
    const now = d.now?.() ?? Date.now();
    const wait = loginLimiter.retryAfter(key, now);
    if (wait !== null) {
      return json(429, { error: 'rate_limited', message: 'Too many sign-in attempts. Try again later.' }, [],
        { 'Retry-After': String(wait) });
    }
    const clear = [googleNonceCookie(cfg, '')];            // the nonce is used once, whatever happens next
    let body: unknown;
    try {
      body = await readJson(req, 10000);
    } catch {
      return json(400, { error: 'invalid_request', message: 'Google sign-in failed. Try again.' }, clear);
    }
    const credential = (body as { credential?: unknown } | undefined)?.credential;
    const nonce = parseCookies(req.headers.get('cookie')).get(cfg.cookies.googleNonce) ?? '';
    if (typeof credential !== 'string' || credential.length < 20 || credential.length > 8192
      || !/^[A-Za-z0-9_-]{43}$/.test(nonce)) {
      return json(400, { error: 'google_restart', message: 'The Google sign-in expired or was already used. Start again.' }, clear);
    }
    const r = await backend(cfg, { method: 'POST', path: 'auth/google/admin', body: { id_token: credential, nonce }, fetchImpl: d.fetchImpl });
    if (r.status === 429) {
      return json(429, { error: 'rate_limited', message: 'Too many sign-in attempts. Try again later.' }, clear,
        r.retryAfter ? { 'Retry-After': r.retryAfter } : {});
    }
    if (r.status === 403 || r.status === 401 || r.status === 422) {
      loginLimiter.hit(key, now);
      return json(403, { error: 'not_admin', message: 'This Google account does not have administrator access.' }, clear);
    }
    const token = (r.data as { token?: unknown } | null)?.token;
    if (r.status !== 200 || typeof token !== 'string' || !/^[A-Za-z0-9_-]{20,200}$/.test(token)) {
      return json(502, { error: 'backend_unavailable', message: 'Google sign-in is unavailable right now. Try again.' }, clear);
    }
    return finishLogin(cfg, token, d, key, now, '', clear);
  });
}

// ------------------------------------------------------------------ logout
export async function logout(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    const bad = checkMutation(cfg, req);
    if (bad) return json(403, { error: bad, message: 'This request was refused. Reload the page and try again.' });
    const token = sessionToken(cfg, req);
    if (token) {
      // revoke the backend session; the cookie is cleared whatever the backend answers
      await backend(cfg, { method: 'POST', path: 'auth/logout', token, fetchImpl: d.fetchImpl }).catch(() => null);
    }
    return json(200, { ok: true }, [clearSessionCookie(cfg), csrfCookie(cfg, newCsrfToken())]);
  });
}

// ------------------------------------------------------------------ session
export type AdminState =
  | { state: 'ok'; email: string; identity: AdminIdentity }
  | { state: 'anonymous' }
  | { state: 'expired' }
  | { state: 'forbidden' }
  | { state: 'unavailable' };

/** Server-side admin check for a token (used by the session route and the page guard). */
export async function verifyAdmin(cfg: AdminConfig, token: string | null, fetchImpl?: BackendCall['fetchImpl']): Promise<AdminState> {
  if (!token) return { state: 'anonymous' };
  try {
    const r = await backend(cfg, { path: 'admin/me', token, fetchImpl });
    if (r.status === 401) return { state: 'expired' };
    const info = (r.data ?? {}) as AdminMe;
    // Admin 2.0: past the 12-hour admin limit the session still works for learning, but not here
    if (r.status === 200 && info.is_admin === true && info.admin_session_active === false) return { state: 'expired' };
    if (r.status === 200 && info.is_admin === true) return { state: 'ok', email: String(info.email ?? ''), identity: identityOf(info) };
    if (r.status === 200 || r.status === 403) return { state: 'forbidden' };
    return { state: 'unavailable' };
  } catch (e) {
    if (e instanceof BackendUnavailable) return { state: 'unavailable' };
    throw e;
  }
}

export async function session(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    const s = await verifyAdmin(cfg, sessionToken(cfg, req), d.fetchImpl);
    if (s.state === 'ok') return json(200, { authenticated: true, is_admin: true, email: s.email });
    if (s.state === 'unavailable') return json(502, { error: 'backend_unavailable', message: 'The Vocabist API could not be reached.' });
    const clear = s.state === 'expired' ? [clearSessionCookie(cfg)] : [];
    return json(s.state === 'forbidden' ? 403 : 401, { authenticated: false, is_admin: false, reason: s.state }, clear);
  });
}

// ------------------------------------------------------------------ proxy
export async function proxy(req: Request, segments: readonly string[], d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    const method = req.method.toUpperCase();
    if (!PROXY_METHODS.has(method)) return json(405, { error: 'method_not_allowed' });
    const p = checkProxyPath(segments);
    if (!p.ok) return json(404, { error: 'not_found' });
    if (!isSafeMethod(method)) {
      const bad = checkMutation(cfg, req);
      if (bad) return json(403, { error: bad, message: 'This request was refused. Reload the page and try again.' });
    }
    const token = sessionToken(cfg, req);
    if (!token) return json(401, { error: 'session_expired', message: 'Sign in again.' });
    const query = checkQuery(new URL(req.url).search);
    if (query === null) return json(414, { error: 'query_too_long' });

    let body: unknown;
    if (!isSafeMethod(method)) {
      const type = req.headers.get('content-type') ?? '';
      if (req.headers.get('content-length') !== '0' && type && !type.startsWith('application/json')) {
        return json(415, { error: 'unsupported_media_type' });
      }
      try {
        body = await readJson(req, MAX_BODY_BYTES);
      } catch (e) {
        return e instanceof RangeError ? json(413, { error: 'payload_too_large' }) : json(400, { error: 'invalid_json' });
      }
    }

    const r = await backend(cfg, { method, path: p.path, query, token, body, fetchImpl: d.fetchImpl });
    if (r.status === 401) {
      return json(401, { error: 'session_expired', message: 'Your session has ended. Sign in again.' }, [clearSessionCookie(cfg)]);
    }
    if (r.status === 403) {
      // Admin 2.0 refusals carry a code (permission_required, step_up_required, ...): pass the code, message
      // and permission on, so the page can explain it or ask for step-up. Plain 403s stay "forbidden".
      const d = (r.data as { detail?: unknown } | null)?.detail;
      if (d && typeof d === 'object' && typeof (d as { code?: unknown }).code === 'string') {
        const x = d as { code: string; message?: unknown; permission?: unknown };
        const code = /^[a-z_]{3,40}$/.test(x.code) ? x.code : 'forbidden_action';
        return json(403, {
          error: code, code,
          message: typeof x.message === 'string' ? x.message.slice(0, 300) : 'This action is not allowed.',
          ...(typeof x.permission === 'string' && /^[a-z._]{3,60}$/.test(x.permission) ? { permission: x.permission } : {}),
        });
      }
      return json(403, { error: 'forbidden', message: detailText(r.data) ?? 'Administrator access required.' });
    }
    if (r.status >= 500) {
      return json(502, { error: 'backend_error', message: 'The Vocabist API reported an error. Try again.' });
    }
    // backend headers are not passed on (no Set-Cookie, no server details), except Retry-After
    return json(r.status, r.data ?? {}, [], r.retryAfter ? { 'Retry-After': r.retryAfter } : {});
  });
}

// ------------------------------------------------------------------ health
export async function health(req: Request, d: Deps = {}): Promise<Response> {
  return wrap(async () => {
    const cfg = cfgOf(d);
    const s = await verifyAdmin(cfg, sessionToken(cfg, req), d.fetchImpl);
    if (s.state === 'anonymous' || s.state === 'expired') return json(401, { error: 'session_expired' });
    if (s.state === 'forbidden') return json(403, { error: 'forbidden' });
    const now = d.now ?? Date.now;
    const probe = async (path: string) => {
      const t = now();
      try {
        const r = await backend(cfg, { path, raw: true, fetchImpl: d.fetchImpl });
        return { reachable: true, status: r.status, latency_ms: Math.max(0, Math.round(now() - t)), data: r.data };
      } catch {
        return { reachable: false, status: null, latency_ms: null, data: null };
      }
    };
    const [live, ready] = await Promise.all([probe('/healthz'), probe('/readyz')]);
    const checks = ((ready.data ?? {}) as { checks?: Record<string, unknown> }).checks ?? {};
    return json(200, {
      checked_at: new Date(now()).toISOString(),
      admin_api_reachable: s.state === 'ok',
      liveness: { reachable: live.reachable, ok: live.status === 200, latency_ms: live.latency_ms },
      readiness: {
        reachable: ready.reachable,
        ok: ready.status === 200,
        latency_ms: ready.latency_ms,
        // booleans only: never values
        database: typeof checks.database === 'boolean' ? checks.database : null,
        nvidia_configured: typeof checks.nvidia_configured === 'boolean' ? checks.nvidia_configured : null,
      },
    });
  });
}
