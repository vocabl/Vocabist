import type { Metadata } from 'next';
import { ShieldAlert } from 'lucide-react';
import { Logo } from '@/components/shell/Logo';
import { SignOutButton } from '@/components/auth/SignOutButton';

export const metadata: Metadata = { title: 'No administrator access' };

export default function Unauthorized() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4 py-12">
      <div className="w-full max-w-md space-y-5 text-center">
        <div className="flex justify-center"><Logo width={180} /></div>
        <div className="flex justify-center"><span className="rounded-full bg-danger-soft p-3 text-on-danger-soft"><ShieldAlert className="h-7 w-7" aria-hidden /></span></div>
        <h1 className="font-display text-3xl font-semibold">No administrator access</h1>
        <p className="text-sm text-muted">
          This account is not a Vocabist administrator. Administrator access is granted on the backend (ADMIN_EMAILS and, if set,
          ADMIN_USER_IDS); it cannot be changed here.
        </p>
        <div className="flex justify-center"><SignOutButton label="Sign in with another account" variant="secondary" /></div>
      </div>
    </main>
  );
}
