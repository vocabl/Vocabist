import type { Metadata } from 'next';
import { Logo } from '@/components/shell/Logo';
import { LoginForm } from '@/components/auth/LoginForm';
import { safeNext } from '@/lib/server/gate';
import { reasonText } from '@/lib/client/login-schema';

export const metadata: Metadata = { title: 'Sign in' };
export const dynamic = 'force-dynamic';

export default async function LoginPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-3 text-center">
          <Logo width={200} />
          <h1 className="font-display text-3xl font-semibold text-ink">Administration</h1>
        </div>
        <div className="rounded-2xl border border-border bg-surface-2 p-6 shadow-card">
          <LoginForm next={safeNext(one(sp.next))} notice={reasonText(one(sp.reason))} />
        </div>
      </div>
    </main>
  );
}
