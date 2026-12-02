import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import { storage } from '@/src/utils/storage';

// Public API base URL. The build-time default comes from EXPO_PUBLIC_BACKEND_URL
// (eas.json / EAS environment); preview builds can also set it at runtime on the
// Server screen (stored on the device). It is not a secret: the app never holds
// NVIDIA or Supabase keys — every AI and database call goes through the API.
const BUILD_BASE_URL = normalizeBase((process.env.EXPO_PUBLIC_BACKEND_URL as string | undefined) || '');
const SERVER_KEY = 'vocabist.serverUrl';
const TOKEN_KEY = 'vocabist.token';
const DEFAULT_TIMEOUT_MS = 30000;

let baseUrl = BUILD_BASE_URL;
/** `${server}/api` — a live binding, updated when the server address changes. */
export let API = `${baseUrl}/api`;

export function normalizeBase(url: string): string {
  return url.trim().replace(/\/+$/, '').replace(/\/api$/, '');
}

export function apiConfigured(): boolean {
  return baseUrl.length > 0;
}

export function currentServer(): string {
  return baseUrl;
}

export function buildDefaultServer(): string {
  return BUILD_BASE_URL;
}

/** Load a server address saved on this device (falls back to the build default). */
export async function initServer(): Promise<void> {
  try {
    const saved = await storage.getItem(SERVER_KEY);
    if (saved) setBase(saved);
  } catch {
    /* keep build default */
  }
}

function setBase(url: string) {
  baseUrl = normalizeBase(url);
  API = `${baseUrl}/api`;
}

/** Check that `url` is a reachable Vocabist API, then use it from now on. */
export async function saveServer(url: string): Promise<void> {
  const candidate = normalizeBase(url);
  if (!/^https?:\/\/[^\s/]+/i.test(candidate)) {
    throw new ApiError(0, 'Enter a full address starting with https:// or http://', true);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const res = await fetch(`${candidate}/api/`, { signal: controller.signal, headers: { Accept: 'application/json' } });
    const body = await res.json().catch(() => null);
    if (!res.ok || body?.service !== 'vocabist') {
      throw new ApiError(res.status, 'That address answered, but it is not a Vocabist server.');
    }
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(0, 'Could not reach that address. Check it and your connection.', true);
  } finally {
    clearTimeout(timer);
  }
  setBase(candidate);
  await storage.setItem(SERVER_KEY, candidate);
}

export async function resetServer(): Promise<void> {
  setBase(BUILD_BASE_URL);
  await storage.removeItem(SERVER_KEY);
}

// ---- session token: Keychain / Keystore on devices, local storage on web ----
let inMemoryToken: string | null = null;
const secure = Platform.OS !== 'web';

export async function loadToken(): Promise<string | null> {
  if (inMemoryToken) return inMemoryToken;
  if (secure) {
    inMemoryToken = await SecureStore.getItemAsync(TOKEN_KEY).catch(() => null);
    if (!inMemoryToken) {
      // one-time migration from the older AsyncStorage location
      const legacy = await storage.getItem(TOKEN_KEY);
      if (legacy) {
        await SecureStore.setItemAsync(TOKEN_KEY, legacy).catch(() => {});
        await storage.removeItem(TOKEN_KEY);
        inMemoryToken = legacy;
      }
    }
  } else {
    inMemoryToken = await storage.getItem(TOKEN_KEY);
  }
  return inMemoryToken;
}

export async function setToken(token: string | null): Promise<void> {
  inMemoryToken = token;
  if (secure) {
    if (token) await SecureStore.setItemAsync(TOKEN_KEY, token);
    else await SecureStore.deleteItemAsync(TOKEN_KEY).catch(() => {});
    await storage.removeItem(TOKEN_KEY);
  } else if (token) await storage.setItem(TOKEN_KEY, token);
  else await storage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;
  /** true when the request never reached the server (offline, DNS, timeout, no server set). */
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
  if (!apiConfigured()) throw new ApiError(0, 'No server is set. Open Server settings to connect.', true);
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
