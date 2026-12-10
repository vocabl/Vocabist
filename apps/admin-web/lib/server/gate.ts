// Page-request gate used by middleware.ts (pure: standard Request in, decision out).
// Only the presence of a session cookie is checked here (fast, at the edge); the protected
// layout verifies administrator access with the backend on every page render.

import type { AdminConfig } from './config.ts';
import { parseCookies } from './cookies.ts';

export const PUBLIC_PATHS = ['/login', '/unauthorized'];

export function isPublicPath(pathname: string): boolean {
  return PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/** A same-site path to return to after login, or "/" (no open redirects). */
export function safeNext(next: string | null | undefined): string {
  if (!next || next.length > 300) return '/';
  if (!next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return '/';
  if (!/^\/[A-Za-z0-9/_\-.~%?=&]*$/.test(next)) return '/';
  if (isPublicPath(next.split('?')[0] ?? '')) return '/';
  return next;
}

export type GateDecision =
  | { kind: 'next'; setCsrf: boolean }
  | { kind: 'redirect'; location: string; setCsrf: boolean };

export function gate(cfg: AdminConfig, req: Request): GateDecision {
  const url = new URL(req.url);
  const cookies = parseCookies(req.headers.get('cookie'));
  const setCsrf = !/^[A-Za-z0-9_-]{43}$/.test(cookies.get(cfg.cookies.csrf) ?? '');
  if (url.pathname.startsWith('/api/') || isPublicPath(url.pathname)) return { kind: 'next', setCsrf };
  if (!cookies.get(cfg.cookies.session)) {
    const next = safeNext(url.pathname + url.search);
    const location = next === '/' ? '/login' : `/login?next=${encodeURIComponent(next)}`;
    return { kind: 'redirect', location, setCsrf };
  }
  return { kind: 'next', setCsrf };
}
