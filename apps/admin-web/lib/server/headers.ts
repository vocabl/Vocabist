// Content-Security-Policy with a per-request nonce (set in middleware.ts). Static headers: next.config.ts.

/** Google Identity Services (https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid#content_security_policy),
 *  allowed only when ADMIN_WEB_GOOGLE_CLIENT_ID is set. */
export const GOOGLE_GSI = {
  script: 'https://accounts.google.com/gsi/client',
  frame: 'https://accounts.google.com/gsi/',
  connect: 'https://accounts.google.com/gsi/',
  style: 'https://accounts.google.com/gsi/style',
} as const;

/** Scripts only from this site with the request's nonce ('strict-dynamic' for Next's chunks);
 *  connections only to this site (the browser never talks to the backend directly), plus Google's sign-in
 *  library, frame and endpoints when Google sign-in is configured. */
export function cspFor(nonce: string, dev: boolean, google = false): string {
  const g = (v: string) => (google ? ` ${v}` : '');
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${g(GOOGLE_GSI.script)}${dev ? " 'unsafe-eval'" : ''}`,
    `style-src 'self' 'unsafe-inline'${g(GOOGLE_GSI.style)}`,
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self'${g(GOOGLE_GSI.connect)}${dev ? ' ws: wss:' : ''}`,
    `frame-src ${google ? GOOGLE_GSI.frame : "'none'"}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    ...(dev ? [] : ['upgrade-insecure-requests']),
  ].join('; ');
}

/** Google's sign-in popup needs to keep its opener: same-origin-allow-popups only when Google is configured. */
export function coopFor(google: boolean): string {
  return google ? 'same-origin-allow-popups' : 'same-origin';
}
