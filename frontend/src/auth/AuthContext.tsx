import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, ApiError, apiConfigured, initServer, loadToken, setToken } from '@/src/api/client';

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
  loading: boolean;
  signInEmail: (email: string, password: string) => Promise<void>;
  signUpEmail: (email: string, password: string, name: string) => Promise<void>;
  /** Exchange a Google ID token (from native Google sign-in) for a Vocabist session. */
  signInGoogleIdToken: (idToken: string) => Promise<void>;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthState>({} as AuthState);
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const checkExisting = useCallback(async () => {
    try {
      const token = await loadToken();
      if (!token) {
        setUser(null);
        return;
      }
      const data = await api<{ user: User }>('/auth/me');
      setUser(data.user);
    } catch (e) {
      // Only an explicit rejection ends the session. When offline, keep the stored
      // token so the learner is still signed in once the connection returns.
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
        await setToken(null);
        setUser(null);
      }
    }
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      await initServer();
      if (apiConfigured()) await checkExisting();
      if (alive) setLoading(false);
    })();
    return () => {
      alive = false;
    };
  }, [checkExisting]);

  const finish = useCallback(async (data: { token: string; user: User }) => {
    await setToken(data.token);
    setUser(data.user);
  }, []);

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
      await api('/auth/logout', { method: 'POST' });
    } catch {
      /* ignore */
    }
    await setToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{ user, loading, signInEmail, signUpEmail, signInGoogleIdToken, signOut, refresh: checkExisting }}
    >
      {children}
    </AuthContext.Provider>
  );
}
