// What the browser may ask the backend for through /api/proxy/*. Only the backend's admin API
// (/api/admin/*), which itself requires an administrator session on every request
// (admin_routes.get_current_admin). Authentication endpoints, learner endpoints and anything
// outside /api/admin are not reachable through the proxy.

export const PROXY_METHODS = new Set(['GET', 'POST', 'PATCH', 'PUT']);
export const MAX_BODY_BYTES = 1024 * 1024;
export const MAX_QUERY_LENGTH = 2000;

const SEGMENT = /^[A-Za-z0-9._~@:-]{1,200}$/;

export type PathCheck = { ok: true; path: string } | { ok: false };

/** segments: the decoded catch-all route segments after /api/proxy/. */
export function checkProxyPath(segments: readonly string[]): PathCheck {
  if (segments.length < 2 || segments.length > 8 || segments[0] !== 'admin') return { ok: false };
  for (const s of segments) {
    if (!SEGMENT.test(s) || s === '.' || s === '..') return { ok: false };
  }
  return { ok: true, path: segments.map((s) => encodeURIComponent(s)).join('/') };
}

export function checkQuery(search: string): string | null {
  const q = search.startsWith('?') ? search.slice(1) : search;
  if (q.length > MAX_QUERY_LENGTH) return null;
  return q;
}
