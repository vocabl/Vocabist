'use client';

// Re-authentication for step-up actions (Pro grants, reset links, protected models, privileged flags).
// The password goes to this site's BFF and on to POST /api/admin/step-up; it is never stored or logged here.
// The backend issues a 10-minute grant bound to this session; the refused request is then retried once.
import { useEffect, useRef, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { Button, Field, Input } from '@/components/ui/primitives';
import { Dialog } from '@/components/ui/Dialog';
import { ApiError, adminSend, setStepUpHandler } from '@/lib/client/api';

const LABELS: Record<string, string> = {
  'entitlements.grant': 'grant Pro', 'entitlements.revoke': 'revoke Pro', 'support.reset': 'send a password reset',
  'ai.protected': 'change a protected AI model', 'flags.manage_privileged': 'change a privileged feature flag',
  'admins.manage': 'change administrator roles',
};

export function StepUpHost({ methods }: { methods: string[] }) {
  const [pending, setPending] = useState<{ permission: string | null } | null>(null);
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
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
  };

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await adminSend('POST', 'step-up', { method: 'password', password }, { noStepUp: true });
      finish(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Re-authentication failed.');
    } finally {
      setBusy(false);
    }
  };

  if (!pending) return null;
  const what = pending.permission ? LABELS[pending.permission] ?? 'continue' : 'continue';
  const hasPassword = methods.includes('password');
  return (
    <Dialog open onClose={() => finish(false)} title="Confirm it's you"
      description={`To ${what}, confirm your identity. The confirmation lasts 10 minutes for this session only.`}
      footer={hasPassword ? (
        <>
          <Button variant="secondary" onClick={() => finish(false)} disabled={busy}>Cancel</Button>
          <Button onClick={submit} disabled={busy || !password} icon={<ShieldCheck className="h-4 w-4" aria-hidden />}>
            {busy ? 'Checking…' : 'Confirm'}
          </Button>
        </>
      ) : <Button variant="secondary" onClick={() => finish(false)}>Close</Button>}>
      {hasPassword ? (
        <form onSubmit={(e) => { e.preventDefault(); if (password && !busy) void submit(); }}>
          <Field label="Password" htmlFor="stepup-password" error={error ?? undefined}>
            <Input id="stepup-password" type="password" autoComplete="current-password" autoFocus value={password}
              onChange={(e) => setPassword(e.target.value)} maxLength={1024} />
          </Field>
        </form>
      ) : (
        <p className="text-sm text-ink-2" role="status">
          This account signs in with Google only. Google re-authentication is supported by the backend but is not yet
          available on this site (it needs a Google web client and a content-security-policy change). Ask another
          administrator with a password to perform this action.
        </p>
      )}
    </Dialog>
  );
}
