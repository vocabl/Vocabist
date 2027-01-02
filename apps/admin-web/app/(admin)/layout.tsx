import Link from 'next/link';
import type { ReactNode } from 'react';
import { AppShell } from '@/components/shell/AppShell';
import { Logo } from '@/components/shell/Logo';
import { requireAdmin } from '@/lib/server/page-guard';
import { config } from '@/lib/server/config.ts';

export const dynamic = 'force-dynamic';

// Every protected page: the administrator is verified with the backend (GET /api/admin/me with the
// session token, server-side) before anything renders. Non-admins and expired sessions are redirected.
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const admin = await requireAdmin();
  if (!admin.apiReachable) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
        <Logo width={180} />
        <h1 className="font-display text-3xl font-semibold">The Vocabist API is unreachable</h1>
        <p className="max-w-md text-sm text-muted">
          Your administrator access could not be verified, so nothing is shown. Check Platform health later or the backend status on Render.
        </p>
        <Link href="/" className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-on-brand">Try again</Link>
      </main>
    );
  }
  const id = admin.identity;
  return (
    <AppShell email={admin.email} roles={id?.roles ?? []} permissions={id?.permissions ?? []}
      stepUpMethods={id?.stepUpMethods ?? []} configurationProblems={id?.configurationProblems ?? []}
      googleClientId={config().googleClientId}>
      {children}
    </AppShell>
  );
}
