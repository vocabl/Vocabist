// Server components only: verify the administrator for a page render (every request).
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { config } from './config.ts';
import { verifyAdmin, type AdminIdentity } from './handlers.ts';

export type PageAdmin = { email: string; apiReachable: boolean; identity: AdminIdentity | null };

export async function requireAdmin(): Promise<PageAdmin> {
  const cfg = config();
  const jar = await cookies();
  const raw = jar.get(cfg.cookies.session)?.value ?? null;
  const token = raw && /^[A-Za-z0-9_-]{20,200}$/.test(raw) ? raw : null;
  const s = await verifyAdmin(cfg, token);
  if (s.state === 'ok') return { email: s.email, apiReachable: true, identity: s.identity };
  if (s.state === 'anonymous') redirect('/login');
  if (s.state === 'expired') redirect('/login?reason=expired');
  if (s.state === 'forbidden') redirect('/unauthorized');
  // the backend is unreachable: render the shell with an outage notice (no data can load)
  return { email: '', apiReachable: false, identity: null };
}
