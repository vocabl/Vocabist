// Cookie parsing and serialisation (no framework). The session cookie holds the backend's opaque
// session token: HttpOnly (no JavaScript access), Secure, SameSite=Strict, Path=/.

import type { AdminConfig } from './config.ts';

export function parseCookies(header: string | null | undefined): Map<string, string> {
  const out = new Map<string, string>();
  for (const part of (header ?? '').split(';')) {
    const i = part.indexOf('=');
    if (i <= 0) continue;
    const name = part.slice(0, i).trim();
    const value = part.slice(i + 1).trim();
    if (!name || out.has(name)) continue;              // first wins (browsers send the most specific first)
    try {
      out.set(name, decodeURIComponent(value));
    } catch {
      /* malformed value: ignored */
    }
  }
  return out;
}

type CookieOpts = { httpOnly: boolean; maxAge: number; secure: boolean };

export function serializeCookie(name: string, value: string, o: CookieOpts): string {
  if (!/^[A-Za-z0-9_-]+$/.test(name.replace(/^__Host-/, ''))) throw new Error('bad cookie name');
  if (!/^[A-Za-z0-9._~-]*$/.test(value)) throw new Error('bad cookie value');
  const parts = [`${name}=${value}`, 'Path=/', `Max-Age=${Math.max(0, Math.floor(o.maxAge))}`, 'SameSite=Strict'];
  if (o.secure) parts.push('Secure');
  if (o.httpOnly) parts.push('HttpOnly');
  return parts.join('; ');
}

export function sessionCookie(cfg: AdminConfig, token: string): string {
  return serializeCookie(cfg.cookies.session, token, { httpOnly: true, maxAge: cfg.sessionMaxAgeSeconds, secure: cfg.secureCookies });
}

export function clearSessionCookie(cfg: AdminConfig): string {
  return serializeCookie(cfg.cookies.session, '', { httpOnly: true, maxAge: 0, secure: cfg.secureCookies });
}

/** Readable by this site's JavaScript (double-submit CSRF); useless to other origins. */
export function csrfCookie(cfg: AdminConfig, token: string): string {
  return serializeCookie(cfg.cookies.csrf, token, { httpOnly: false, maxAge: 60 * 60 * 24, secure: cfg.secureCookies });
}

export function sessionToken(cfg: AdminConfig, req: Request): string | null {
  const t = parseCookies(req.headers.get('cookie')).get(cfg.cookies.session);
  // the backend issues secrets.token_urlsafe(32) (43 chars); accept a sane opaque token only
  return t && /^[A-Za-z0-9_-]{20,200}$/.test(t) ? t : null;
}
