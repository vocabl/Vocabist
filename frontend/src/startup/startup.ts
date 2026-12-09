/**
 * Startup logic with no React Native imports, so it can be unit-tested in plain
 * Node (see frontend/tests/). Three things live here:
 *
 *  1. API base-URL resolution (one authoritative production URL).
 *  2. `withTimeout`, used to bound every startup-critical async step.
 *  3. `bootstrapSession`, the cold-start sequence: server config -> stored token
 *     -> GET /auth/me. It always returns a result; it never hangs and never
 *     throws.
 *
 * Do not add relative imports here; the tests load this file directly.
 */

// ---------------------------------------------------------------------------
// 1. API base URL
// ---------------------------------------------------------------------------

/** The one authoritative production API address (Render service vocabist-api-staging). */
export const PRODUCTION_API_URL = 'https://vocabist-api-staging.onrender.com';

export function normalizeBase(url: string): string {
  return url.trim().replace(/\/+$/, '').replace(/\/api$/, '');
}

export function isHttpUrl(url: string): boolean {
  return /^https?:\/\/[^\s/]+/i.test(url);
}

export type ApiConfigInput = {
  /** process.env.EXPO_PUBLIC_BACKEND_URL (inlined at build time). Used only by builds that allow overriding. */
  envUrl?: string | null;
  /** true in development builds (Metro / dev client). */
  isDev: boolean;
  /** process.env.EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE; '1' lets a release build use the Server screen. */
  allowOverrideFlag?: string | null;
  /** Server address saved on the device by the Server screen, if any. */
  saved?: string | null;
};

export type ApiConfig = {
  /** The address built into this app. Never empty. */
  buildBase: string;
  /** The address to use right now. Never empty. */
  base: string;
  /** Whether the Server screen may change the address on this build. */
  overrideEnabled: boolean;
  /** A saved address exists that this build must ignore and delete. */
  discardSaved: boolean;
};

export function resolveApiConfig(input: ApiConfigInput): ApiConfig {
  const overrideEnabled = input.isDev || input.allowOverrideFlag === '1';
  // Release builds always use PRODUCTION_API_URL. A stale EXPO_PUBLIC_BACKEND_URL (for
  // example an old value in the EAS dashboard) cannot redirect them. Only builds that
  // allow overriding may take the address from the environment.
  const env = normalizeBase(input.envUrl ?? '');
  const buildBase = overrideEnabled && isHttpUrl(env) ? env : PRODUCTION_API_URL;

  const saved = normalizeBase(input.saved ?? '');
  const useSaved = overrideEnabled && isHttpUrl(saved);
  return {
    buildBase,
    base: useSaved ? saved : buildBase,
    overrideEnabled,
    discardSaved: !overrideEnabled && !!input.saved,
  };
}

// ---------------------------------------------------------------------------
// 2. Timeouts
// ---------------------------------------------------------------------------

export class TimeoutError extends Error {
  constructor(label: string, ms: number) {
    super(`${label} timed out after ${ms}ms`);
    this.name = 'TimeoutError';
  }
}

/** Resolve/reject with `promise`, or reject with TimeoutError after `ms`. */
export function withTimeout<T>(promise: Promise<T>, ms: number, label: string): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  // If the timeout wins, the original promise may reject later; keep that from being "unhandled".
  promise.catch(() => {});
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new TimeoutError(label, ms)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

// ---------------------------------------------------------------------------
// 3. Session bootstrap
// ---------------------------------------------------------------------------

export type FailureReason = 'network' | 'timeout' | 'server' | 'config';

export type BootResult<U> =
  | { kind: 'signed-in'; user: U }
  /** `expired`: the server rejected the saved token (it was cleared). `unreadable`: the token could not be read from storage (nothing deleted). */
  | { kind: 'signed-out'; reason: 'no-session' | 'expired' | 'unreadable' }
  /** The server could not be reached or errored. The saved token is kept. */
  | { kind: 'unreachable'; reason: FailureReason };

export type BootDeps<U> = {
  /** Load an address saved on the device (dev builds only). */
  initServer: () => Promise<void>;
  isConfigured: () => boolean;
  loadToken: () => Promise<string | null>;
  /** GET /auth/me. Rejects with an error carrying `status` and/or `network`/`code`. */
  fetchMe: () => Promise<U>;
  /** Remove only the session token. */
  clearToken: () => Promise<void>;
  sleep: (ms: number) => Promise<void>;
  /** Diagnostics. Callers must never pass tokens, passwords or keys. */
  log: (event: string, fields?: Record<string, string | number | boolean>) => void;
};

export type BootOptions = {
  /** Limit for each local storage read. */
  storageTimeoutMs?: number;
  /** Limit for each GET /auth/me attempt (also enforced here in case fetch itself hangs). */
  meTimeoutMs?: number;
  /** Total GET /auth/me attempts before giving up. */
  attempts?: number;
  retryDelayMs?: number;
};

type Failure = { rejected: boolean; reason: FailureReason; status: number };

function classify(e: unknown): Failure {
  const err = e as { status?: number; network?: boolean; code?: string; name?: string } | null;
  const status = typeof err?.status === 'number' ? err.status : 0;
  if (status === 401 || status === 403) return { rejected: true, reason: 'server', status };
  if (err?.name === 'TimeoutError' || err?.code === 'timeout') return { rejected: false, reason: 'timeout', status };
  if (err?.network) return { rejected: false, reason: 'network', status };
  return { rejected: false, reason: 'server', status };
}

export async function bootstrapSession<U>(deps: BootDeps<U>, options: BootOptions = {}): Promise<BootResult<U>> {
  const { storageTimeoutMs = 5000, meTimeoutMs = 17000, attempts = 2, retryDelayMs = 1500 } = options;
  const t0 = Date.now();
  const step = (event: string, fields: Record<string, string | number | boolean> = {}) =>
    deps.log(event, { ...fields, elapsedMs: Date.now() - t0 });

  // 1. Server address. A storage failure just means "use the build default".
  try {
    await withTimeout(deps.initServer(), storageTimeoutMs, 'initServer');
  } catch (e) {
    step('boot.server_config_failed', { error: (e as Error)?.name ?? 'Error' });
  }
  if (!deps.isConfigured()) {
    step('boot.no_server');
    return { kind: 'unreachable', reason: 'config' };
  }

  // 2. Saved session token.
  let token: string | null = null;
  try {
    token = await withTimeout(deps.loadToken(), storageTimeoutMs, 'loadToken');
  } catch (e) {
    step('boot.token_unreadable', { error: (e as Error)?.name ?? 'Error' });
    return { kind: 'signed-out', reason: 'unreadable' };
  }
  if (!token) {
    step('boot.no_session');
    return { kind: 'signed-out', reason: 'no-session' };
  }

  // 3. Validate it. Retry transient failures; only an explicit 401/403 ends the session.
  let last: Failure = { rejected: false, reason: 'network', status: 0 };
  for (let attempt = 1; attempt <= attempts; attempt++) {
    try {
      const user = await withTimeout(deps.fetchMe(), meTimeoutMs, 'auth/me');
      step('boot.signed_in', { attempt });
      return { kind: 'signed-in', user };
    } catch (e) {
      last = classify(e);
      step('boot.me_failed', { attempt, status: last.status, reason: last.rejected ? 'rejected' : last.reason });
      if (last.rejected) {
        try {
          await deps.clearToken();
        } catch {
          /* the token is unusable either way */
        }
        return { kind: 'signed-out', reason: 'expired' };
      }
      if (attempt < attempts) await deps.sleep(retryDelayMs);
    }
  }
  return { kind: 'unreachable', reason: last.reason };
}

// ---------------------------------------------------------------------------
// 4. Routing decision
// ---------------------------------------------------------------------------

export type RouteUser = { onboarded: boolean } | null;
export type AuthStatus = 'booting' | 'ready' | 'unreachable';

export const ROUTE_WELCOME = '/(auth)/welcome';
export const ROUTE_ONBOARDING = '/onboarding';
export const ROUTE_HOME = '/(tabs)/home';

/**
 * Where the app must go, given the auth state and the current first path segment
 * (`undefined` or 'index' at the root URL '/').
 * Returns null when the user is already somewhere valid.
 *
 * Every (user, location) pair resolves. In particular a signed-in, onboarded user
 * at the root goes Home. The root screen is only a placeholder, so any state that
 * leaves it unresolved is an infinite spinner.
 */
export function routeFor(
  status: AuthStatus,
  user: RouteUser,
  firstSegment: string | undefined,
  secondSegment?: string,
): string | null {
  if (status !== 'ready') return null;
  const inAuth = firstSegment === '(auth)';
  // A reset link may be opened while signed in; let it finish (it signs out at the end).
  if (inAuth && secondSegment === 'reset-password') return null;
  const inOnboarding = firstSegment === 'onboarding';
  const atRoot = firstSegment === undefined || firstSegment === '' || firstSegment === 'index';
  if (!user) return inAuth ? null : ROUTE_WELCOME;
  if (!user.onboarded) return inOnboarding ? null : ROUTE_ONBOARDING;
  if (inAuth || inOnboarding || atRoot) return ROUTE_HOME;
  return null;
}

// ---------------------------------------------------------------------------
// 5. HTTP exchange with one deadline
// ---------------------------------------------------------------------------

export class NetworkFailure extends Error {
  code?: 'timeout' | 'cancelled';
  constructor(message: string, code?: 'timeout' | 'cancelled') {
    super(message);
    this.name = 'NetworkFailure';
    this.code = code;
  }
}

export type FetchLike = (
  url: string,
  init: { method: string; headers: Record<string, string>; body?: string; signal?: AbortSignal },
) => Promise<{ status: number; ok: boolean; text: () => Promise<string> }>;

/**
 * One request, one deadline covering connecting, headers AND the response body.
 * Abort is requested when time runs out, and the call is also raced against the
 * deadline in case the platform ignores the abort signal. Throws NetworkFailure
 * (never hangs). HTTP error statuses are returned, not thrown.
 */
export async function exchange(
  fetchImpl: FetchLike,
  url: string,
  init: { method: string; headers: Record<string, string>; body?: string },
  timeoutMs: number,
  /** The caller's cancel (e.g. a Cancel button); aborting it ends the request like the deadline. */
  signal?: AbortSignal,
): Promise<{ status: number; ok: boolean; data: any }> {
  const controller = new AbortController();
  if (signal?.aborted) throw new NetworkFailure('Cancelled.', 'cancelled');
  signal?.addEventListener('abort', () => controller.abort(), { once: true });
  const run = (async () => {
    let res;
    try {
      res = await fetchImpl(url, { ...init, signal: controller.signal });
    } catch (e) {
      if (signal?.aborted) throw new NetworkFailure('Cancelled.', 'cancelled');
      if ((e as Error)?.name === 'AbortError') throw new NetworkFailure('The server took too long to respond.', 'timeout');
      throw new NetworkFailure('No connection. Check your internet and try again.');
    }
    let text: string;
    try {
      text = await res.text();
    } catch (e) {
      if ((e as Error)?.name === 'AbortError') throw new NetworkFailure('The server took too long to respond.', 'timeout');
      throw new NetworkFailure('No connection. Check your internet and try again.');
    }
    let data: any = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }
    return { status: res.status, ok: res.ok, data };
  })();
  try {
    return await withTimeout(run, timeoutMs, 'request');
  } catch (e) {
    if (e instanceof TimeoutError) throw new NetworkFailure('The server took too long to respond.', 'timeout');
    throw e;
  } finally {
    controller.abort();
  }
}

// ---------------------------------------------------------------------------
// 6. Single flight, resume policy, splash guard
// ---------------------------------------------------------------------------

/** Concurrent calls share one in-flight run; a new run starts only after it ends. */
export function createSingleFlight<T>(fn: () => Promise<T>): () => Promise<T> {
  let inflight: Promise<T> | null = null;
  return () => {
    if (inflight) return inflight;
    const run = fn().finally(() => {
      inflight = null;
    });
    inflight = run;
    return run;
  };
}

export type ResumeAction = 'boot' | 'refresh' | null;

/**
 * What to do when the app state changes. `leftAt` is when it last left the foreground
 * (null if it has not). Returning to the foreground retries a failed startup, or
 * re-validates a signed-in session that has been away longer than `revalidateAfterMs`.
 */
export function resumeAction(
  next: string,
  leftAt: number | null,
  now: number,
  status: AuthStatus,
  signedIn: boolean,
  revalidateAfterMs: number,
): ResumeAction {
  if (next !== 'active') return null;
  if (status === 'unreachable') return 'boot';
  if (status === 'ready' && signedIn && leftAt !== null && now - leftAt > revalidateAfterMs) return 'refresh';
  return null;
}

/**
 * Hides the native splash screen exactly once, no matter what. `release()` hides it
 * now; otherwise it hides itself after `maxMs`. Create it at module load so it
 * runs even if React never renders.
 */
export function createSplashGuard(hide: () => void | Promise<unknown>, maxMs: number, onTimeout?: () => void) {
  let done = false;
  const finish = () => {
    if (done) return false;
    done = true;
    clearTimeout(timer);
    try {
      const r = hide();
      if (r && typeof (r as Promise<unknown>).catch === 'function') (r as Promise<unknown>).catch(() => {});
    } catch {
      /* already hidden or unavailable */
    }
    return true;
  };
  const timer = setTimeout(() => {
    if (finish()) onTimeout?.();
  }, maxMs);
  return { release: () => void finish(), isDone: () => done };
}

// ---------------------------------------------------------------------------
// 7. Startup trace (diagnostics)
// ---------------------------------------------------------------------------

export type TraceFields = Record<string, string | number | boolean | null | undefined>;
export type TraceEntry = { t: number; phase: string; fields: TraceFields };

const SECRET_KEY = /token|password|passwd|secret|authorization|api[-_]?key|bearer|credential|cookie/i;

/** Keep only plain, non-secret values; anything with a secret-looking key is dropped. */
export function sanitizeFields(fields: TraceFields = {}): TraceFields {
  const out: TraceFields = {};
  for (const [k, v] of Object.entries(fields)) {
    if (SECRET_KEY.test(k)) continue;
    if (typeof v === 'string') out[k] = v.length > 80 ? `${v.slice(0, 80)}...` : v;
    else if (v === null || v === undefined || typeof v === 'number' || typeof v === 'boolean') out[k] = v;
  }
  return out;
}

/**
 * Timestamped startup phases. `t` is ms since the trace was created. Lines go to
 * `sink` (console, so visible with `adb logcat`) and the last entries are kept so
 * the UI can show which phase is stuck.
 */
export function createTrace(now: () => number, sink: (line: string) => void, keep = 100) {
  const t0 = now();
  const entries: TraceEntry[] = [];
  return {
    mark(phase: string, fields?: TraceFields) {
      const entry = { t: now() - t0, phase, fields: sanitizeFields(fields) };
      entries.push(entry);
      if (entries.length > keep) entries.shift();
      try {
        sink(`[startup] +${entry.t}ms ${phase} ${JSON.stringify(entry.fields)}`);
      } catch {
        /* logging must never break startup */
      }
    },
    entries: () => entries.slice(),
    last: () => (entries.length ? entries[entries.length - 1] : null),
  };
}

// ---------------------------------------------------------------------------
// 8. Landing, stall detection, navigation gating, diagnostic state
// ---------------------------------------------------------------------------

/** The user has reached a real screen: the session is known and the URL left the root placeholder. */
export function isLanded(status: AuthStatus, pathname: string | null | undefined): boolean {
  return status === 'ready' && !!pathname && pathname !== '/';
}

/**
 * Where to navigate now, or null. Navigation is attempted only once the root
 * navigator reports a navigation state (`navReady`); a replace issued before
 * that can be dropped by the router, leaving the root placeholder on screen.
 */
export function navTarget(
  status: AuthStatus,
  user: RouteUser,
  firstSegment: string | undefined,
  navReady: boolean,
  secondSegment?: string,
): string | null {
  if (!navReady) return null;
  return routeFor(status, user, firstSegment, secondSegment);
}

export type StallLimits = { bootingMs: number; readyMs: number };

/**
 * Whether to show the stall diagnostic. `sinceStatusMs` is the time since the auth
 * status last changed. Booting may legitimately take a while (two /auth/me attempts),
 * so it gets a longer limit; once the session is known, landing on a screen should take
 * well under a second, so `readyMs` is short. The connection-error screen is never
 * replaced (it already explains itself and has Retry).
 */
export function isStalled(sinceStatusMs: number, status: AuthStatus, landed: boolean, limits: StallLimits): boolean {
  if (landed || status === 'unreachable') return false;
  return sinceStatusMs >= (status === 'booting' ? limits.bootingMs : limits.readyMs);
}

/** Small key/value board for the on-screen diagnostic (status, pathname, nav readiness...). */
export function createDiagState() {
  const values: Record<string, string> = {};
  return {
    set(key: string, value: string | number | boolean | null | undefined) {
      if (SECRET_KEY.test(key)) return;
      values[key] = value === null || value === undefined ? '-' : String(value).slice(0, 80);
    },
    snapshot: () => ({ ...values }),
  };
}
