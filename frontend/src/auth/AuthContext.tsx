import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';
import { api, ApiError, apiConfigured, initServer, loadToken, setToken } from '@/src/api/client';
import { clearRecentSearches } from '@/src/utils/recentSearches';
import { clearResume } from '@/src/utils/resume';
import { bootstrapSession, withTimeout, type BootResult, type FailureReason } from '@/src/startup/startup';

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

/** Startup/diagnostic log line. Never receives tokens, passwords or keys. */
function logStartup(event: string, fields: Record<string, string | number | boolean> = {}) {
  console.log(`[startup] ${event} ${JSON.stringify(fields)}`);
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
  const bootRun = useRef<Promise<void> | null>(null);
  const refreshRun = useRef<Promise<void> | null>(null);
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
  const boot = useCallback((): Promise<void> => {
    if (bootRun.current) return bootRun.current;
    setStatus('booting');
    const run = (async () => {
      let result: BootResult<User>;
      try {
        result = await withTimeout(
          bootstrapSession<User>({
            initServer,
            isConfigured: apiConfigured,
            loadToken,
            fetchMe: async () => (await api<{ user: User }>('/auth/me', { timeoutMs: ME_TIMEOUT_MS })).user,
            clearToken: () => setToken(null),
            sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
            log: logStartup,
          }),
          BOOT_CEILING_MS,
          'startup',
        );
      } catch (e) {
        logStartup('boot.ceiling', { error: (e as Error)?.name ?? 'Error' });
        result = { kind: 'unreachable', reason: 'timeout' };
      }
      apply(result);
    })().finally(() => {
      bootRun.current = null;
    });
    bootRun.current = run;
    return run;
  }, [apply]);

  useEffect(() => {
    alive.current = true;
    boot();
    return () => {
      alive.current = false;
    };
  }, [boot]);

  /**
   * Re-read the signed-in user (after onboarding, a purchase, or returning to the app).
   * Only an explicit 401/403 signs the user out; any other failure keeps the session.
   */
  const refresh = useCallback((): Promise<void> => {
    if (refreshRun.current) return refreshRun.current;
    const run = (async () => {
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
          if (alive.current) setUser(null);
        } else {
          logStartup('refresh.failed', { status: e instanceof ApiError ? e.status : 0 });
        }
      }
    })().finally(() => {
      refreshRun.current = null;
    });
    refreshRun.current = run;
    return run;
  }, []);

  // Returning to the app: retry a failed startup, or re-check a session that has been idle a while.
  useEffect(() => {
    let leftAt: number | null = null;
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active') {
        if (leftAt === null) leftAt = Date.now();
        return;
      }
      const away = leftAt === null ? 0 : Date.now() - leftAt;
      leftAt = null;
      if (statusRef.current === 'unreachable') void boot();
      else if (statusRef.current === 'ready' && userRef.current && away > RESUME_REVALIDATE_MS) void refresh();
    });
    return () => sub.remove();
  }, [boot, refresh]);

  const retry = useCallback(() => {
    void boot();
  }, [boot]);

  const finish = useCallback(async (data: { token: string; user: User }) => {
    qc.clear();
    await setToken(data.token);
    setUser(data.user);
  }, [qc]);

  const signInEmail = useCallback(async (email: string, password: string) => {
    await finish(await api<{ token: string; user: User }>('/auth/login', {
      method: 'POST', auth: false, body: { email, password },
    }));
  }, [finish]);

  const signUpEmail = useCallback(async (email: string, password: string, name: string) => {
    await finish(await api<{ token: string; user: User }>('/auth/register', {
      method: 'POST', auth: false, body: { email, password, name },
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
