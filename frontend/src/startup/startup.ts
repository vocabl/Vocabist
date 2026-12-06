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
