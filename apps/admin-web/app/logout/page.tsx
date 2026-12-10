import type { Metadata } from 'next';
import { Logo } from '@/components/shell/Logo';
import { SignOutButton } from '@/components/auth/SignOutButton';

export const metadata: Metadata = { title: 'Sign out' };

// Sign-out is a POST with the CSRF token (never a GET link that another site could trigger).
export default function LogoutPage() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm space-y-5 text-center">
        <div className="flex justify-center"><Logo width={180} /></div>
        <h1 className="font-display text-3xl font-semibold">Sign out of Vocabist Admin?</h1>
        <p className="text-sm text-muted">Your session is ended on the Vocabist backend as well.</p>
        <div className="flex justify-center"><SignOutButton /></div>
      </div>
    </main>
  );
}
