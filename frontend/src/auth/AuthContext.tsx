import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';
import { api, ApiError, apiConfigured, initServer, loadToken, onSessionExpiry, setToken } from '@/src/api/client';
import { clearRecentSearches } from '@/src/utils/recentSearches';
import { clearResume } from '@/src/utils/resume';
import {
  bootstrapSession, createSingleFlight, resumeAction, withTimeout, type BootResult, type FailureReason,
} from '@/src/startup/startup';
import { trace } from '@/src/startup/trace';

export type User = {
  user_id: string;
  email: string;
  name: string;
  picture?: string | null;
  onboarded: boolean;
  tier: string;
};

type AuthState = {
  user: User | null;
  /**
   * booting: restoring the saved session. ready: user is known (or signed out).
   * unreachable: the server could not be reached; the saved session is kept and
   * `retry` tries again.
   */
  status: 'booting' | 'ready' | 'unreachable';
  /** Why startup failed, while status is 'unreachable'. */
  failure: FailureReason | null;
  retry: () => void;
  signInEmail: (email: string, password: string) => Promise<void>;
  signUpEmail: (email: string, password: string, name: string) => Promise<void>;
  /** Exchange a Google ID token (from native Google sign-in) for a Vocabist session. */
  signInGoogleIdToken: (idToken: string) => Promise<void>;
  signOut: () => Promise<void>;
  forgetAccount: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthState>({} as AuthState);
export const useAuth = () => useContext(AuthContext);

/** Startup phase log. Never receives tokens, passwords or keys. */
function logStartup(event: string, fields: Record<string, string | number | boolean> = {}) {
  trace.mark(event, fields);
}

/** Hard ceiling for the whole cold start, on top of each step's own limit. */
const BOOT_CEILING_MS = 60_000;
/** Re-check the session when the app returns after being away this long. */
const RESUME_REVALIDATE_MS = 5 * 60_000;
/** GET /auth/me limit for startup and resume checks. */
const ME_TIMEOUT_MS = 15_000;

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthState['status']>('booting');
  const [failure, setFailure] = useState<FailureReason | null>(null);
  const qc = useQueryClient();
  const alive = useRef(true);
  // Latest values for the AppState listener, which is registered once.
  const statusRef = useRef(status);
  const userRef = useRef(user);
  useEffect(() => {
    statusRef.current = status;
    userRef.current = user;
  }, [status, user]);

  // Nothing cached for one student may be shown to the next one on this device.
  const forgetLocalData = useCallback(async () => {
    // stop requests still in flight first, so a late answer cannot refill the cache for the next user
    await qc.cancelQueries().catch(() => {});
    qc.clear();
    await Promise.all([clearRecentSearches(), clearResume()]);
  }, [qc]);

  const apply = useCallback((result: BootResult<User>) => {
    if (!alive.current) return;
    if (result.kind === 'signed-in') {
      setUser(result.user);
      setFailure(null);
      setStatus('ready');
    } else if (result.kind === 'signed-out') {
      setUser(null);
      setFailure(null);
      setStatus('ready');
    } else {
      setFailure(result.reason);
      setStatus('unreachable');
    }
  }, []);

  /** Cold start (and Retry). Concurrent calls share one run. */
  const boot = useMemo(
    // The refs are read when boot() runs (effects, Retry), never during render.
    // eslint-disable-next-line react-hooks/refs
    () => createSingleFlight(async () => {
      trace.mark('auth.bootstrap.start');
      setStatus('booting');
      let result: BootResult<User>;
      try {
        result = await withTimeout(
          bootstrapSession<User>({
            initServer,
            isConfigured: apiConfigured,
            loadToken: async () => {
              trace.mark('session.read.start');
              try {
                const t = await loadToken();
                trace.mark('session.read.end', { hasSession: !!t });
                return t;
              } catch (e) {
                trace.mark('session.read.failed', { error: (e as Error)?.name ?? 'Error' });
                throw e;
              }
            },
            fetchMe: async () => {
              const t0 = Date.now();
              trace.mark('auth.me.start');
              try {
                const user = (await api<{ user: User }>('/auth/me', { timeoutMs: ME_TIMEOUT_MS })).user;
                trace.mark('auth.me.end', { ok: true, ms: Date.now() - t0 });
                return user;
              } catch (e) {
                trace.mark('auth.me.end', {
                  ok: false, ms: Date.now() - t0,
                  status: e instanceof ApiError ? e.status : 0,
                  timeout: e instanceof ApiError && e.code === 'timeout',
                });
                throw e;
              }
            },
            clearToken: () => setToken(null),
            sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
            log: logStartup,
          }),
          BOOT_CEILING_MS,
          'startup',
        );
      } catch (e) {
        trace.mark('auth.bootstrap.ceiling', { error: (e as Error)?.name ?? 'Error' });
        result = { kind: 'unreachable', reason: 'timeout' };
      }
      trace.mark('auth.bootstrap.end', {
        result: result.kind,
        reason: result.kind === 'signed-in' ? undefined : result.reason,
      });
      apply(result);
    }),
    [apply],
  );

  useEffect(() => {
    alive.current = true;
    trace.mark('auth.provider.mounted');
    void boot();
    return () => {
      alive.current = false;
    };
  }, [boot]);

  /**
   * Re-read the signed-in user (after onboarding, a purchase, or returning to the app).
   * Only an explicit 401/403 signs the user out; any other failure keeps the session.
   */
  const refresh = useMemo(
    // The refs are read when refresh() runs (effects, events), never during render.
    // eslint-disable-next-line react-hooks/refs
    () => createSingleFlight(async () => {
      try {
        const token = await loadToken();
        if (!token) {
          if (alive.current) setUser(null);
          return;
        }
        const data = await api<{ user: User }>('/auth/me', { timeoutMs: ME_TIMEOUT_MS });
        if (alive.current) setUser(data.user);
      } catch (e) {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
          await setToken(null).catch(() => {});
          await forgetLocalData().catch(() => {});
          if (alive.current) setUser(null);
        } else {
          trace.mark('auth.refresh.failed', { status: e instanceof ApiError ? e.status : 0 });
        }
      }
    }),
    [forgetLocalData],
  );

  // A session that ended on the server (401 on any request) is re-checked once, and the learner
  // is signed out only when /auth/me confirms it. refresh() is single-flight, so many failing
  // requests at once cause one check.
  useEffect(() => {
    onSessionExpiry(() => { void refresh(); });
    return () => onSessionExpiry(null);
  }, [refresh]);

  // Returning to the app: retry a failed startup, or re-check a session that has been idle a while.
  // boot/refresh are single-flight, so repeated foreground/background changes never stack up.
  useEffect(() => {
    let leftAt: number | null = null;
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active') {
        if (leftAt === null) leftAt = Date.now();
        return;
      }
      const action = resumeAction(next, leftAt, Date.now(), statusRef.current, !!userRef.current, RESUME_REVALIDATE_MS);
      leftAt = null;
      if (action === 'boot') void boot();
      else if (action === 'refresh') void refresh();
    });
    return () => sub.remove();
  }, [boot, refresh]);

  const retry = useCallback(() => {
    void boot();
  }, [boot]);

  const finish = useCallback(async (data: { token: string; user: User }) => {
    await qc.cancelQueries().catch(() => {});
    qc.clear();
    await setToken(data.token);
    setUser(data.user);
  }, [qc]);

  const signInEmail = useCallback(async (email: string, password: string) => {
    await finish(await api<{ token: string; user: User }>('/auth/login', {
      method: 'POST', auth: false, body: { email, password }, timeoutMs: 25_000,
    }));
  }, [finish]);

  const signUpEmail = useCallback(async (email: string, password: string, name: string) => {
    await finish(await api<{ token: string; user: User }>('/auth/register', {
      method: 'POST', auth: false, body: { email, password, name }, timeoutMs: 25_000,
    }));
  }, [finish]);

  const signInGoogleIdToken = useCallback(async (idToken: string) => {
    await finish(await api<{ token: string; user: User }>('/auth/google', {
      method: 'POST', auth: false, body: { id_token: idToken },
    }));
  }, [finish]);

  const signOut = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST', timeoutMs: 8000 });
    } catch {
      /* ignore */
    }
    await setToken(null);
    await forgetLocalData();
    setUser(null);
  }, [forgetLocalData]);

  /** After the server has deleted the account: drop the token and all local data. */
  const forgetAccount = useCallback(async () => {
    await setToken(null);
    await forgetLocalData();
    setUser(null);
  }, [forgetLocalData]);

  return (
    <AuthContext.Provider
      value={{ user, status, failure, retry, signInEmail, signUpEmail, signInGoogleIdToken, signOut, forgetAccount, refresh }}
    >
      {children}
    </AuthContext.Provider>
  );
}
