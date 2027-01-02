'use client';

// Re-authentication for step-up actions (Pro grants, reset links, protected models, privileged flags, roles).
// Password: sent to this site's BFF and on to POST /api/admin/step-up; never stored or logged here.
// Google (Google-only administrators, OI-01): a Google sign-in with the backend's session-bound, single-use nonce;
// the backend verifies signature, issuer, audience, subject, auth_time (10 minutes) and the nonce.
// The backend issues a 10-minute grant bound to this session; the refused request is then retried once.
import { useEffect, useRef, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { Button, Field, Input } from '@/components/ui/primitives';
import { Dialog } from '@/components/ui/Dialog';
import { GoogleButton } from '@/components/auth/GoogleButton';
import { ApiError, adminGet, adminSend, setStepUpHandler } from '@/lib/client/api';

const LABELS: Record<string, string> = {
  'entitlements.grant': 'grant Pro', 'entitlements.revoke': 'revoke Pro', 'support.reset': 'send a password reset',
  'ai.protected': 'change a protected AI model', 'flags.manage_privileged': 'change a privileged feature flag',
  'admins.manage': 'change administrator roles',
};

const GOOGLE_MESSAGES: Record<string, string> = {
  google_not_fresh: 'Google did not confirm a sign-in in the last 10 minutes. Choose your account again; Google may ask for your password.',
  google_wrong_account: 'That is not the Google account linked to this administrator. Choose the linked account.',
  google_replayed: 'That Google sign-in was already used. Sign in with Google again.',
  google_not_linked: 'No Google account is linked to this administrator (ADMIN_GOOGLE_SUBJECTS). Ask a super_admin.',
  google_unconfigured: 'Google re-authentication is not configured on the backend (GOOGLE_OAUTH_CLIENT_IDS).',
  step_up_rate_limited: 'Too many attempts. Wait a few minutes and try again.',
};

export function StepUpHost({ methods, googleClientId = null }: { methods: string[]; googleClientId?: string | null }) {
  const [pending, setPending] = useState<{ permission: string | null } | null>(null);
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [googleKey, setGoogleKey] = useState(0);
  const resolver = useRef<((ok: boolean) => void) | null>(null);

  useEffect(() => {
    setStepUpHandler((permission) => new Promise<boolean>((resolve) => {
      resolver.current = resolve;
      setPassword('');
      setError(null);
      setPending({ permission });
    }));
    return () => setStepUpHandler(null);
  }, []);

  const finish = (ok: boolean) => {
    resolver.current?.(ok);
    resolver.current = null;
    setPending(null);
    setPassword('');
    setBusy(false);
  };

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await adminSend('POST', 'step-up', { method: 'password', password }, { noStepUp: true });
      finish(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Re-authentication failed.');
      setBusy(false);
    }
  };

  const submitGoogle = async (idToken: string) => {
    setBusy(true);
    setError(null);
    try {
      await adminSend('POST', 'step-up', { method: 'google', id_token: idToken }, { noStepUp: true });
      finish(true);
    } catch (e) {
      const code = e instanceof ApiError ? e.code : '';
      setError(GOOGLE_MESSAGES[code] ?? (e instanceof ApiError ? e.message : 'Google re-authentication failed.'));
      setBusy(false);
      setGoogleKey((k) => k + 1);                  // a fresh nonce and button for the retry
    }
  };

  if (!pending) return null;
  const what = pending.permission ? LABELS[pending.permission] ?? 'continue' : 'continue';
  const hasPassword = methods.includes('password');
  const hasGoogle = methods.includes('google') && !!googleClientId;
  const googleOnlyUnconfigured = !hasPassword && methods.includes('google') && !googleClientId;
  return (
    <Dialog open onClose={() => finish(false)} title="Confirm it's you"
      description={`To ${what}, confirm your identity. The confirmation lasts 10 minutes for this session only.`}
      footer={(
        <>
          <Button variant="secondary" onClick={() => finish(false)} disabled={busy && hasPassword}>Cancel</Button>
          {hasPassword ? (
            <Button onClick={submit} disabled={busy || !password} icon={<ShieldCheck className="h-4 w-4" aria-hidden />}>
              {busy ? 'Checking…' : 'Confirm'}
            </Button>
          ) : null}
        </>
      )}>
      <div className="space-y-4">
        {error ? <p className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-on-danger-soft" role="alert">{error}</p> : null}
        {hasPassword ? (
          <form onSubmit={(e) => { e.preventDefault(); if (password && !busy) void submit(); }}>
            <Field label="Password" htmlFor="stepup-password">
              <Input id="stepup-password" type="password" autoComplete="current-password" autoFocus value={password}
                onChange={(e) => setPassword(e.target.value)} maxLength={1024} />
            </Field>
          </form>
        ) : null}
        {hasGoogle ? (
          <section aria-label="Google re-authentication" className="space-y-2">
            {hasPassword ? <p className="text-xs text-muted">Or confirm with the Google account linked to this administrator.</p>
              : <p className="text-sm text-ink-2">Confirm with the Google account linked to this administrator.</p>}
            <GoogleButton clientId={googleClientId!} refreshKey={googleKey} disabled={busy}
              getNonce={async () => (await adminGet<{ nonce: string }>('step-up/nonce')).nonce}
              onCredential={(t) => { void submitGoogle(t); }} />
            {busy && !hasPassword ? <p className="text-xs text-muted" role="status">Checking with the server…</p> : null}
            <p className="text-xs text-muted">Closed the Google window? Press the button again, or Cancel.</p>
          </section>
        ) : null}
        {googleOnlyUnconfigured ? (
          <p className="text-sm text-ink-2" role="status">
            This account signs in with Google only, and Google re-authentication is not configured on this site
            (ADMIN_WEB_GOOGLE_CLIENT_ID). Nothing was changed. Ask the site operator to configure it, or ask another
            administrator to perform this action.
          </p>
        ) : null}
      </div>
    </Dialog>
  );
}
