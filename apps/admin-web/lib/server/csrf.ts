// CSRF protection for every state-changing request (login included):
//  1. Origin must be one of this site's origins; without an Origin header, the browser's
//     Sec-Fetch-Site must say same-origin. Anything else is refused.
//  2. Double-submit token: the X-Vocabist-CSRF header must equal the CSRF cookie. Other sites
//     cannot read the cookie, and __Host- prevents subdomains from planting one.
//  3. The session cookie is SameSite=Strict, so it is not sent on cross-site requests anyway.

import type { AdminConfig } from './config.ts';
import { parseCookies } from './cookies.ts';

export const CSRF_HEADER = 'x-vocabist-csrf';
const TOKEN_RE = /^[A-Za-z0-9_-]{43}$/;

export function newCsrfToken(): string {
  const b = new Uint8Array(32);
  crypto.getRandomValues(b);
  let s = '';
  for (const x of b) s += String.fromCharCode(x);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function originAllowed(cfg: AdminConfig, req: Request): boolean {
  const origin = req.headers.get('origin');
  if (origin) return cfg.allowedOrigins.has(origin);
  return req.headers.get('sec-fetch-site') === 'same-origin';
}

function equal(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i += 1) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

export function csrfTokenValid(cfg: AdminConfig, req: Request): boolean {
  const header = req.headers.get(CSRF_HEADER) ?? '';
  const cookie = parseCookies(req.headers.get('cookie')).get(cfg.cookies.csrf) ?? '';
  return TOKEN_RE.test(header) && TOKEN_RE.test(cookie) && equal(header, cookie);
}

export type CsrfFailure = 'bad_origin' | 'bad_csrf_token';

export function checkMutation(cfg: AdminConfig, req: Request): CsrfFailure | null {
  if (!originAllowed(cfg, req)) return 'bad_origin';
  if (!csrfTokenValid(cfg, req)) return 'bad_csrf_token';
  return null;
}

export function isSafeMethod(method: string): boolean {
  return method === 'GET' || method === 'HEAD';
}
