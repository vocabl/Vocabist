import { storage } from '@/src/utils/storage';

// Public API base URL, injected at build time (eas.json / EAS environment). It is
// not a secret: the mobile app never holds NVIDIA or Supabase keys — every AI and
// database call goes through the Vocabist API.
const BASE_URL = ((process.env.EXPO_PUBLIC_BACKEND_URL as string | undefined) || '').replace(/\/+$/, '');
export const API = `${BASE_URL}/api`;
export const API_CONFIGURED = BASE_URL.length > 0;
const TOKEN_KEY = 'vocabist.token';
const DEFAULT_TIMEOUT_MS = 30000;

let inMemoryToken: string | null = null;

export async function loadToken(): Promise<string | null> {
  if (inMemoryToken) return inMemoryToken;
  inMemoryToken = await storage.getItem(TOKEN_KEY);
  return inMemoryToken;
}

export async function setToken(token: string | null): Promise<void> {
  inMemoryToken = token;
  if (token) await storage.setItem(TOKEN_KEY, token);
  else await storage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;
  /** true when the request never reached the server (offline, DNS, timeout). */
  network: boolean;
  constructor(status: number, message: string, network = false) {
    super(message);
    this.status = status;
    this.network = network;
  }
}

type Options = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  /** Abort after this many ms (Visual Capture passes a longer limit). */
  timeoutMs?: number;
};

export async function api<T = any>(path: string, opts: Options = {}): Promise<T> {
  const { method = 'GET', body, auth = true, timeoutMs = DEFAULT_TIMEOUT_MS } = opts;
  if (!API_CONFIGURED) throw new ApiError(0, 'The app is not connected to a server.', true);
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (auth) {
    const token = await loadToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (e: any) {
    const timedOut = e?.name === 'AbortError';
    throw new ApiError(0, timedOut ? 'The server took too long to respond.' : 'No connection. Check your internet and try again.', true);
  } finally {
    clearTimeout(timer);
  }
  const text = await res.text();
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || `Request failed (${res.status})`;
    throw new ApiError(res.status, typeof msg === 'string' ? msg : 'Request failed');
  }
  return data as T;
}

/** Resolve a server-provided media path (absolute or /tts/...) to a playable URL. */
export function mediaUrl(url: string): string {
  return /^https?:\/\//.test(url) ? url : `${API}${url.startsWith('/') ? '' : '/'}${url}`;
}
