import { vi } from 'vitest';

export type Route = { match: RegExp; status?: number; body: unknown; method?: string };

/** fetch mock: the first matching route answers; every call is recorded. */
export function mockApi(routes: Route[]) {
  const calls: { url: string; method: string; body: unknown; headers: Headers }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET';
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined, headers: new Headers(init.headers) });
    const r = routes.find((x) => x.match.test(url) && (!x.method || x.method === method));
    if (!r) return new Response(JSON.stringify({ error: 'not_found' }), { status: 404, headers: { 'content-type': 'application/json' } });
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { 'content-type': 'application/json' } });
  });
  globalThis.fetch = f as unknown as typeof fetch;
  return calls;
}
