// Browser-side API access. Every call goes to this site (/api/...), never to the backend: the
// session cookie is HttpOnly and is added server-side. State-changing calls send the CSRF token
// from the (readable) CSRF cookie as a header.

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: unknown;
  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const TIMEOUT_MS = 25000;

export function csrfToken(cookieString: string = typeof document === 'undefined' ? '' : document.cookie): string {
  for (const part of cookieString.split(';')) {
    const [k, v] = part.trim().split('=');
    if ((k === '__Host-vx_csrf' || k === 'vx_csrf') && v) return decodeURIComponent(v);
  }
  return '';
}

/** Gate codes from a 400/422 publish answer: {detail: {readiness: {blocking: [{code}]}}}. */
export function gateCodes(detail: unknown): string[] {
  const d = detail as { detail?: { readiness?: { blocking?: { code?: string }[] } } } | undefined;
  return (d?.detail?.readiness?.blocking ?? []).map((b) => String(b.code ?? '')).filter(Boolean);
}

function messageOf(status: number, body: unknown): string {
  const b = body as { message?: unknown; detail?: unknown } | null;
  if (typeof b?.message === 'string') return b.message;
  if (typeof b?.detail === 'string') return b.detail;
  if (b?.detail && typeof b.detail === 'object' && typeof (b.detail as { message?: unknown }).message === 'string') {
    return String((b.detail as { message: string }).message);
  }
  if (status === 404) return 'Not found.';
  if (status === 409) return 'This item changed meanwhile. Reload and try again.';
  return 'The request failed. Try again.';
}

export type Query = Record<string, string | number | boolean | null | undefined>;

export function qs(query?: Query): string {
  if (!query) return '';
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '') continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : '';
}

let onSessionEnd: ((reason: 'expired' | 'forbidden') => void) | null = null;
/** Called once by the app shell: sends the user to /login or /unauthorized. */
export function setSessionEndHandler(fn: (reason: 'expired' | 'forbidden') => void): void {
  onSessionEnd = fn;
}

export async function request<T>(url: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const method = init.method ?? 'GET';
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (method !== 'GET') headers['x-vocabist-csrf'] = csrfToken();
  if (init.body !== undefined) headers['Content-Type'] = 'application/json';
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  const onAbort = () => ctl.abort();
  init.signal?.addEventListener('abort', onAbort);
  let res: Response;
  try {
    res = await fetch(url, {
      method, headers, credentials: 'same-origin', cache: 'no-store', signal: ctl.signal,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
  } catch {
    if (init.signal?.aborted) throw new ApiError(0, 'aborted', 'Cancelled.');
    throw new ApiError(0, 'network', ctl.signal.aborted ? 'The request timed out. Try again.' : 'You appear to be offline. Try again.');
  } finally {
    clearTimeout(timer);
    init.signal?.removeEventListener('abort', onAbort);
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const code = String((body as { error?: unknown } | null)?.error ?? `http_${res.status}`);
    if (res.status === 401 && code === 'session_expired') onSessionEnd?.('expired');
    if (res.status === 403 && code === 'forbidden') onSessionEnd?.('forbidden');
    throw new ApiError(res.status, code, messageOf(res.status, body), body);
  }
  return body as T;
}

/** An admin API path (below /api/admin/), through the same-origin proxy. */
export function adminGet<T>(path: string, query?: Query, signal?: AbortSignal): Promise<T> {
  return request<T>(`/api/proxy/admin/${path}${qs(query)}`, { signal });
}

export function adminSend<T>(method: 'POST' | 'PATCH' | 'PUT', path: string, body?: unknown): Promise<T> {
  return request<T>(`/api/proxy/admin/${path}`, { method, body: body ?? {} });
}
