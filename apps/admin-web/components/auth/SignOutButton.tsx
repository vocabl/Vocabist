'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { LogOut } from 'lucide-react';
import { Button } from '@/components/ui/primitives';
import { request } from '@/lib/client/api';

export function SignOutButton({ label = 'Sign out', variant = 'primary' }: { label?: string; variant?: 'primary' | 'secondary' }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-2">
      <Button variant={variant} loading={busy} icon={<LogOut className="h-4 w-4" aria-hidden />} onClick={async () => {
        setBusy(true);
        setError(null);
        try {
          await request('/api/auth/logout', { method: 'POST', body: {} });
          router.replace('/login?reason=signed_out');
          router.refresh();
        } catch (e) {
          setError(e instanceof Error ? e.message : 'Sign-out failed.');
          setBusy(false);
        }
      }}>{label}</Button>
      {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
    </div>
  );
}
