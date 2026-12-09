import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import { storage } from '@/src/utils/storage';
import {
  exchange, isHttpUrl, NetworkFailure, normalizeBase, resolveApiConfig, TimeoutError, withTimeout,
  type FetchLike,
} from '@/src/startup/startup';
import { isSessionExpiry } from '@/src/utils/requestPolicy';

// Public API base URL. It is not a secret: the app never holds NVIDIA or
// Supabase keys; every AI and database call goes through the API.
//
// The authoritative production address is PRODUCTION_API_URL in
// src/startup/startup.ts. Release builds always use it. Development builds (or
// builds with EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE=1) may use EXPO_PUBLIC_BACKEND_URL
// and the address saved by the Server screen. A release build ignores and deletes
// a saved address, so a stale one can never replace the production URL.
const SERVER_KEY = 'vocabist.serverUrl';
const TOKEN_KEY = 'vocabist.token';
const DEFAULT_TIMEOUT_MS = 30000;
/** Local storage reads must never block startup for long. */
const STORAGE_TIMEOUT_MS = 5000;

const initial = resolveApiConfig({
  envUrl: process.env.EXPO_PUBLIC_BACKEND_URL as string | undefined,
  isDev: __DEV__,
  allowOverrideFlag: process.env.EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE as string | undefined,
});
const BUILD_BASE_URL = initial.buildBase;
const OVERRIDE_ENABLED = initial.overrideEnabled;

let baseUrl = BUILD_BASE_URL;
/** `${server}/api`; a live binding, updated when the server address changes. */
export let API = `${baseUrl}/api`;

export { normalizeBase };

export function apiConfigured(): boolean {
  return baseUrl.length > 0;
}

export function currentServer(): string {
  return baseUrl;
}

export function buildDefaultServer(): string {
  return BUILD_BASE_URL;
}

/** Whether the Server screen may change the address (development builds only by default). */
export function serverOverrideEnabled(): boolean {
  return OVERRIDE_ENABLED;
}

/** Apply a server address saved on this device, if this build allows it. Never throws. */
export async function initServer(): Promise<void> {
  try {
    const saved = await withTimeout(storage.getItem(SERVER_KEY), STORAGE_TIMEOUT_MS, 'read server address');
    const cfg = resolveApiConfig({
      envUrl: process.env.EXPO_PUBLIC_BACKEND_URL as string | undefined,
      isDev: __DEV__,
      allowOverrideFlag: process.env.EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE as string | undefined,
      saved,
    });
    setBase(cfg.base);
    if (cfg.discardSaved) await storage.removeItem(SERVER_KEY).catch(() => {});
  } catch {
    setBase(BUILD_BASE_URL);
  }
}

function setBase(url: string) {
  baseUrl = normalizeBase(url);
  API = `${baseUrl}/api`;
}

/** Check that `url` is a reachable Vocabist API, then use it from now on (development builds). */
export async function saveServer(url: string): Promise<void> {
  if (!OVERRIDE_ENABLED) {
    throw new ApiError(0, 'This build always uses the Vocabist server.', true);
  }
  const candidate = normalizeBase(url);
  if (!isHttpUrl(candidate)) {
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

/**
 * Read the saved session token. Resolves null when there is none; rejects with
 * TimeoutError if the device keystore does not answer in time (the stored token is
 * left untouched in that case).
 */
export async function loadToken(): Promise<string | null> {
  if (inMemoryToken) return inMemoryToken;
  if (secure) {
    try {
      inMemoryToken = await withTimeout(SecureStore.getItemAsync(TOKEN_KEY), STORAGE_TIMEOUT_MS, 'read session');
    } catch (e) {
      if (e instanceof TimeoutError) throw e;
      inMemoryToken = null;
    }
    if (!inMemoryToken) {
      // one-time migration from the older AsyncStorage location
      const legacy = await withTimeout(storage.getItem(TOKEN_KEY), STORAGE_TIMEOUT_MS, 'read legacy session');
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
  /** 'timeout' when the request exceeded its time limit; 'cancelled' when the caller aborted it. */
  code?: 'timeout' | 'cancelled';
  /** The server's structured `detail` when it is an object (e.g. publish-gate results). */
  detail?: unknown;
  constructor(status: number, message: string, network = false, code?: 'timeout' | 'cancelled', detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.network = network;
    this.code = code;
    this.detail = detail;
  }
}

type Options = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  /** Abort after this many ms (Visual Capture passes a longer limit). */
  timeoutMs?: number;
  /** Cancel from the caller (an upload's Cancel button). */
  signal?: AbortSignal;
};

// Set by the auth layer: called when a request with a token gets 401 (see isSessionExpiry).
let sessionExpiryHandler: (() => void) | null = null;
export function onSessionExpiry(fn: (() => void) | null): void {
  sessionExpiryHandler = fn;
}

export async function api<T = any>(path: string, opts: Options = {}): Promise<T> {
  const { method = 'GET', body, auth = true, timeoutMs = DEFAULT_TIMEOUT_MS, signal } = opts;
  if (!apiConfigured()) throw new ApiError(0, 'No server is set. Open Server settings to connect.', true);
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (auth) {
    // A keystore that cannot be read must not block the request; the server answers 401 instead.
    const token = await loadToken().catch(() => null);
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  // One deadline covers connecting, headers AND the response body (see exchange()).
  let res: { status: number; ok: boolean; data: any };
  try {
    res = await exchange(
      fetch as unknown as FetchLike,
      `${API}${path}`,
      { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined },
      timeoutMs,
      signal,
    );
  } catch (e) {
    if (e instanceof NetworkFailure) throw new ApiError(0, e.message, true, e.code);
    throw e;
  }
  const data = res.data;
  if (!res.ok) {
    if (sessionExpiryHandler && isSessionExpiry(res.status, path, !!headers.Authorization)) {
      try { sessionExpiryHandler(); } catch { /* never let the handler hide the request's own error */ }
    }
    const detail = data && data.detail;
    const msg = (typeof detail === 'string' && detail)
      || (detail && typeof detail === 'object' && typeof detail.message === 'string' && detail.message)
      || (data && typeof data.message === 'string' && data.message)
      || `Request failed (${res.status})`;
    throw new ApiError(res.status, msg, false, undefined, detail && typeof detail === 'object' ? detail : undefined);
  }
  return data as T;
}

/** Resolve a server-provided media path (absolute or /tts/...) to a playable URL. */
export function mediaUrl(url: string): string {
  return /^https?:\/\//.test(url) ? url : `${API}${url.startsWith('/') ? '' : '/'}${url}`;
}
