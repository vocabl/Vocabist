// The only place that talks to the FastAPI backend. Server-side only: the token is added here
// and never leaves the server. Redirects are not followed (a redirect must not carry the token).

import type { AdminConfig } from './config.ts';

export type BackendResult = {
  status: number;
  /** Parsed JSON body, or null when the body was empty or not JSON. */
  data: unknown;
  retryAfter: string | null;
};

export class BackendUnavailable extends Error {
  readonly reason: 'timeout' | 'network' | 'bad_response';
  constructor(reason: 'timeout' | 'network' | 'bad_response') {
    super(`backend ${reason}`);
    this.reason = reason;
  }
}

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export type BackendCall = {
  method?: string;
  /** Path below /api/ (e.g. "auth/login", "admin/dashboard"), or an absolute path when raw. */
  path: string;
  raw?: boolean;
  query?: string;
  token?: string | null;
  body?: unknown;
  fetchImpl?: FetchLike;
};

const MAX_RESPONSE_BYTES = 10 * 1024 * 1024;

export async function backend(cfg: AdminConfig, call: BackendCall): Promise<BackendResult> {
  const url = `${cfg.apiBase}${call.raw ? call.path : `/api/${call.path}`}${call.query ? `?${call.query}` : ''}`;
  const headers: Record<string, string> = { Accept: 'application/json', 'User-Agent': 'vocabist-admin-web' };
  if (call.token) headers.Authorization = `Bearer ${call.token}`;
  let body: string | undefined;
  if (call.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(call.body);
  }
  const f: FetchLike = call.fetchImpl ?? ((i, init) => fetch(i, init));
  let res: Response;
  try {
    res = await f(url, {
      method: call.method ?? 'GET',
      headers,
      body,
      redirect: 'manual',
      cache: 'no-store',
      signal: AbortSignal.timeout(cfg.timeoutMs),
    });
  } catch (e) {
    const name = e instanceof Error ? e.name : '';
    throw new BackendUnavailable(name === 'TimeoutError' || name === 'AbortError' ? 'timeout' : 'network');
  }
  if (res.status >= 300 && res.status < 400) throw new BackendUnavailable('bad_response');
  const text = await res.text();
  if (text.length > MAX_RESPONSE_BYTES) throw new BackendUnavailable('bad_response');
  let data: unknown = null;
  if (text && (res.headers.get('content-type') ?? '').includes('json')) {
    try {
      data = JSON.parse(text);
    } catch {
      throw new BackendUnavailable('bad_response');
    }
  }
  return { status: res.status, data, retryAfter: res.headers.get('retry-after') };
}

/** The backend's `detail` when it is a short plain string (FastAPI HTTPException); else null. */
export function detailText(data: unknown): string | null {
  if (data && typeof data === 'object' && 'detail' in data) {
    const d = (data as { detail: unknown }).detail;
    if (typeof d === 'string' && d.length <= 300) return d;
  }
  return null;
}
