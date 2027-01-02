import { NextResponse, type NextRequest } from 'next/server';
import { config as adminConfig } from './lib/server/config.ts';
import { csrfCookie } from './lib/server/cookies.ts';
import { newCsrfToken } from './lib/server/csrf.ts';
import { gate } from './lib/server/gate.ts';
import { coopFor, cspFor } from './lib/server/headers.ts';

// Every page and API request: a per-request CSP nonce, a CSRF cookie when missing, and a redirect
// to /login for protected pages without a session cookie. Administrator rights are verified with
// the backend by the protected layout (app/(admin)/layout.tsx) and by the backend on every proxied call.
export function middleware(req: NextRequest) {
  const nonce = newCsrfToken().slice(0, 24);
  const dev = process.env.NODE_ENV !== 'production';
  let cfg;
  try {
    cfg = adminConfig();
  } catch {
    const csp = cspFor(nonce, dev);
    return new NextResponse('The Vocabist admin site is not configured. See docs/ADMIN_WEB_DEPLOYMENT.md.', {
      status: 500, headers: { 'content-type': 'text/plain; charset=utf-8', 'content-security-policy': csp, 'cache-control': 'no-store' },
    });
  }
  const csp = cspFor(nonce, dev, cfg.googleClientId !== null);
  const decision = gate(cfg, req);
  const requestHeaders = new Headers(req.headers);
  requestHeaders.set('x-nonce', nonce);
  requestHeaders.set('content-security-policy', csp);
  const res = decision.kind === 'redirect'
    ? NextResponse.redirect(new URL(decision.location, req.url))
    : NextResponse.next({ request: { headers: requestHeaders } });
  res.headers.set('Content-Security-Policy', csp);
  res.headers.set('Cross-Origin-Opener-Policy', coopFor(cfg.googleClientId !== null));
  if (decision.setCsrf) res.headers.append('Set-Cookie', csrfCookie(cfg, newCsrfToken()));
  return res;
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|brand/|fonts/|icon.png|favicon.ico|robots.txt).*)'],
};
