'use client';

// Google's sign-in button with a fresh single-use nonce for every render (login: this site's BFF nonce cookie;
// step-up: the backend's session-bound nonce). The nonce is renewed before it expires (10 minutes), and after
// any refused attempt (the parent bumps refreshKey), so a retry never reuses one.
import { useCallback, useEffect, useRef, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import { Button } from '@/components/ui/primitives';
import { renderGoogleButton } from '@/lib/client/google';

const RENEW_MS = 9 * 60 * 1000;

export function GoogleButton({ clientId, getNonce, onCredential, refreshKey = 0, text = 'continue_with', disabled = false }: {
  clientId: string;
  getNonce: () => Promise<string>;
  onCredential: (idToken: string) => void;
  refreshKey?: number;
  text?: 'signin_with' | 'continue_with';
  disabled?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const cb = useRef(onCredential);
  cb.current = onCredential;
  const nonceFn = useRef(getNonce);
  nonceFn.current = getNonce;
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const render = async () => {
      setState('loading');
      setError(null);
      try {
        const nonce = await nonceFn.current();
        if (cancelled || !ref.current) return;
        await renderGoogleButton(ref.current, { clientId, nonce, text, onCredential: (t) => cb.current(t) });
        if (cancelled) return;
        setState('ready');
        timer = setTimeout(() => { void render(); }, RENEW_MS);
      } catch (e) {
        if (cancelled) return;
        setState('error');
        const m = e instanceof Error ? e.message : '';
        setError(m === 'timeout' || m === 'blocked' || m === 'unavailable'
          ? 'Google sign-in could not load. Check your connection or content blockers, then try again.'
          : (m || 'Google sign-in could not start. Try again.'));
      }
    };
    void render();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      try { window.google?.accounts?.id?.cancel(); } catch { /* nothing to cancel */ }
    };
  }, [clientId, text, refreshKey, attempt]);

  return (
    <div className="space-y-2" aria-busy={state === 'loading'}>
      <div ref={ref} data-testid="google-button" className={disabled ? 'pointer-events-none opacity-50' : undefined}
        aria-hidden={state !== 'ready'} />
      {state === 'loading' ? <p className="text-xs text-muted" role="status">Loading Google sign-in…</p> : null}
      {state === 'error' ? (
        <div className="space-y-2" role="alert">
          <p className="text-sm text-on-danger-soft">{error}</p>
          <Button variant="secondary" onClick={retry} icon={<RotateCcw className="h-4 w-4" aria-hidden />}>Try again</Button>
        </div>
      ) : null}
    </div>
  );
}
