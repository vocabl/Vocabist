'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Activity, Bell, BookOpen, ChartColumn, ChevronsLeft, ChevronsRight, Cpu, Crown, Gamepad2, GraduationCap, Headphones, LayoutDashboard,
  Library, LifeBuoy, LogOut, Megaphone, Menu, MessagesSquare, Mic, Moon, ScrollText, Settings, Shield, Split, Sun, ToggleRight, User,
  Users, Workflow, X,
} from 'lucide-react';
import { Logo } from './Logo';
import { SECTIONS, isActive, visibleNav } from './nav';
import { AdminProvider, useAdmin } from './AdminContext';
import { StepUpHost } from '@/components/auth/StepUpDialog';
import { cx } from '@/components/ui/primitives';
import { adminGet, request, setSessionEndHandler } from '@/lib/client/api';
import { applyTheme, resolvedDark, storedTheme } from '@/lib/client/theme';
import { num } from '@/lib/client/format';
import { useToast } from '@/components/ui/Toast';
import type { AdminComparison, AdminScenario, WordList } from '@/types/api';

const ICONS: Record<string, typeof Activity> = {
  'layout-dashboard': LayoutDashboard, chart: ChartColumn, users: Users, book: BookOpen, split: Split, chat: MessagesSquare,
  activity: Activity, settings: Settings, cpu: Cpu, 'life-buoy': LifeBuoy, crown: Crown, library: Library, headphones: Headphones,
  mic: Mic, graduation: GraduationCap, workflow: Workflow, gamepad: Gamepad2, megaphone: Megaphone, toggle: ToggleRight,
  scroll: ScrollText, shield: Shield,
};

function NavList({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const pathname = usePathname() ?? '/';
  const { permissions } = useAdmin();
  const items = visibleNav(permissions);
  const sections = SECTIONS.filter((s) => items.some((n) => n.section === s));
  return (
    <nav aria-label="Main" className="space-y-5">
      {sections.map((s) => (
        <div key={s}>
          {!collapsed ? <p className="mb-1.5 px-3 text-[11px] font-semibold uppercase tracking-wider text-on-sidebar/50">{s}</p> : null}
          <ul className="space-y-0.5">
            {items.filter((n) => n.section === s).map((n) => {
              const I = ICONS[n.icon] ?? LayoutDashboard;
              const active = isActive(pathname, n.href);
              return (
                <li key={n.href}>
                  <Link href={n.href} onClick={onNavigate} aria-current={active ? 'page' : undefined} title={collapsed ? n.label : undefined}
                    className={cx('flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                      active ? 'bg-white/10 text-white' : 'text-on-sidebar/80 hover:bg-white/5 hover:text-white', collapsed && 'justify-center px-0')}>
                    <I className={cx('h-[18px] w-[18px] shrink-0', active && 'text-accent')} aria-hidden />
                    {collapsed ? <span className="sr-only">{n.label}</span> : n.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function useClickOutside(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close(); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
  }, [open, close]);
  return ref;
}

type Pending = { words: number | null; situations: number | null; comparisons: number | null };

/** Real review-queue counts from the backend (the only notifications the platform has). */
function Notifications() {
  const { can } = useAdmin();
  if (!can('content.read')) return null;
  return <ReviewQueueBell />;
}

function ReviewQueueBell() {
  const [open, setOpen] = useState(false);
  const [p, setP] = useState<Pending | null>(null);
  const ref = useClickOutside(open, () => setOpen(false));
  useEffect(() => {
    let live = true;
    const load = async () => {
      const [w, s, c] = await Promise.allSettled([
        adminGet<WordList>('vocabulary/review', { limit: 1 }),
        adminGet<{ scenarios: AdminScenario[] }>('scenarios', { status: 'REVIEW' }),
        adminGet<{ comparisons: AdminComparison[] }>('comparisons', { status: 'REVIEW' }),
      ]);
      if (!live) return;
      setP({
        words: w.status === 'fulfilled' ? w.value.total : null,
        situations: s.status === 'fulfilled' ? s.value.scenarios.length : null,
        comparisons: c.status === 'fulfilled' ? c.value.comparisons.length : null,
      });
    };
    void load();
    return () => { live = false; };
  }, []);
  const total = p ? (p.words ?? 0) + (p.situations ?? 0) + (p.comparisons ?? 0) : 0;
  const rows: [string, string, number | null][] = p ? [
    ['Vocabulary awaiting review', '/vocabulary', p.words], ['Situations awaiting review', '/situations?status=REVIEW', p.situations],
    ['Comparisons awaiting review', '/comparisons?status=REVIEW', p.comparisons]] : [];
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="true"
        aria-label={total ? `Review queue: ${total} items` : 'Review queue'} className="relative rounded-lg p-2 text-ink-2 hover:bg-surface-3">
        <Bell className="h-5 w-5" aria-hidden />
        {total ? <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-accent" aria-hidden /> : null}
      </button>
      {open ? (
        <div className="absolute right-0 z-40 mt-2 w-72 rounded-xl border border-border bg-surface-2 p-2 shadow-lg">
          <p className="px-2 pb-1 pt-1 text-xs font-semibold uppercase tracking-wide text-muted">Review queue</p>
          {!p ? <p className="px-2 py-2 text-sm text-muted">Loading…</p> : rows.map(([label, href, n]) => (
            <Link key={href} href={href} onClick={() => setOpen(false)} className="flex items-center justify-between rounded-lg px-2 py-2 text-sm hover:bg-surface-3">
              <span>{label}</span><span className="tabular-nums text-muted">{n === null ? '—' : num(n)}</span>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function ThemeToggle() {
  const [dark, setDark] = useState(false);
  useEffect(() => setDark(resolvedDark(storedTheme())), []);
  return (
    <button type="button" onClick={() => { const d = !dark; setDark(d); applyTheme(d ? 'dark' : 'light'); }}
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'} className="rounded-lg p-2 text-ink-2 hover:bg-surface-3">
      {dark ? <Sun className="h-5 w-5" aria-hidden /> : <Moon className="h-5 w-5" aria-hidden />}
    </button>
  );
}

function ProfileMenu({ email }: { email: string }) {
  const { roles } = useAdmin();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  const toast = useToast();
  const ref = useClickOutside(open, () => setOpen(false));
  const signOut = async () => {
    setBusy(true);
    try {
      await request('/api/auth/logout', { method: 'POST', body: {} });
      router.replace('/login?reason=signed_out');
      router.refresh();
    } catch (e) {
      toast.show(e instanceof Error ? e.message : 'Sign-out failed.', 'error');
      setBusy(false);
    }
  };
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="menu"
        className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-ink-2 hover:bg-surface-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-brand text-on-brand"><User className="h-4 w-4" aria-hidden /></span>
        <span className="hidden max-w-[180px] truncate md:inline">{email}</span>
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 z-40 mt-2 w-64 rounded-xl border border-border bg-surface-2 p-2 shadow-lg">
          <p className="truncate px-2 py-1.5 text-xs text-muted">Signed in as<br /><span className="text-sm text-ink">{email}</span></p>
          <p className="px-2 pb-1.5 text-xs text-muted" data-testid="profile-roles">
            {roles.length ? `Roles: ${roles.map((r) => r.replace(/_/g, ' ')).join(', ')}` : 'No admin role assigned'}
          </p>
          <button type="button" role="menuitem" onClick={signOut} disabled={busy}
            className="mt-1 flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm text-danger hover:bg-danger-soft disabled:opacity-60">
            <LogOut className="h-4 w-4" aria-hidden />{busy ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
      ) : null}
    </div>
  );
}

type ShellProps = {
  email: string; children: ReactNode; roles?: string[]; permissions?: string[]; stepUpMethods?: string[];
  configurationProblems?: string[]; googleClientId?: string | null;
};

export function AppShell({ email, children, roles = [], permissions = [], stepUpMethods = [], configurationProblems = [],
  googleClientId = null }: ShellProps) {
  return (
    <AdminProvider value={{ email, roles, permissions, stepUpMethods, configurationProblems }}>
      <StepUpHost methods={stepUpMethods} googleClientId={googleClientId} />
      <Shell email={email}>{children}</Shell>
    </AdminProvider>
  );
}

function NoRoleNotice() {
  const { roles, configurationProblems } = useAdmin();
  if (roles.length) return null;
  return (
    <div role="alert" className="mb-6 rounded-xl border border-warning/40 bg-warning-soft px-4 py-3 text-sm text-ink">
      <p className="font-medium">Your account has no administrator role.</p>
      <p className="mt-1 text-ink-2">{configurationProblems[0] ?? 'A super admin assigns roles in the server configuration (ADMIN_ROLES).'}</p>
    </div>
  );
}

function Shell({ email, children }: { email: string; children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    setSessionEndHandler((reason) => {
      if (reason === 'expired') router.replace(`/login?reason=expired&next=${encodeURIComponent(window.location.pathname)}`);
      else router.replace('/unauthorized');
    });
  }, [router]);
  useEffect(() => { setCollapsed(localStorageCollapsed()); }, []);
  useEffect(() => setMobileOpen(false), [pathname]);

  const toggle = () => setCollapsed((c) => { rememberCollapsed(!c); return !c; });

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[70] focus:rounded-lg focus:bg-surface-2 focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className={cx('sticky top-0 hidden h-screen shrink-0 flex-col bg-sidebar text-on-sidebar transition-[width] md:flex', collapsed ? 'w-[72px]' : 'w-64')}
        data-testid="sidebar" data-collapsed={collapsed}>
        <div className={cx('flex items-center px-4 py-5', collapsed ? 'justify-center' : 'justify-start')}>
          {collapsed ? <span className="font-display text-2xl font-semibold text-accent" aria-label="Vocabist">V</span> : <Logo width={150} plaque />}
        </div>
        <div className="flex-1 overflow-y-auto px-3 pb-4"><NavList collapsed={collapsed} /></div>
        <button type="button" onClick={toggle} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="m-3 flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs text-on-sidebar/70 hover:bg-white/5 hover:text-white">
          {collapsed ? <ChevronsRight className="h-4 w-4" aria-hidden /> : <><ChevronsLeft className="h-4 w-4" aria-hidden />Collapse</>}
        </button>
      </aside>

      {mobileOpen ? (
        <div className="fixed inset-0 z-50 md:hidden" data-testid="mobile-nav">
          <div className="absolute inset-0 bg-brand/50" onClick={() => setMobileOpen(false)} aria-hidden />
          <div role="dialog" aria-modal="true" aria-label="Navigation" className="absolute inset-y-0 left-0 flex w-72 flex-col bg-sidebar text-on-sidebar">
            <div className="flex items-center justify-between px-4 py-5">
              <Logo width={140} plaque />
              <button type="button" onClick={() => setMobileOpen(false)} aria-label="Close navigation" className="rounded-lg p-2 hover:bg-white/10">
                <X className="h-5 w-5" aria-hidden />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto px-3 pb-4"><NavList collapsed={false} onNavigate={() => setMobileOpen(false)} /></div>
          </div>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center gap-3 border-b border-border bg-surface/90 px-4 backdrop-blur md:px-8">
          <button type="button" onClick={() => setMobileOpen(true)} aria-label="Open navigation" aria-expanded={mobileOpen}
            className="rounded-lg p-2 text-ink-2 hover:bg-surface-3 md:hidden"><Menu className="h-5 w-5" aria-hidden /></button>
          <span className="font-display text-lg font-semibold text-ink md:hidden">Vocabist Admin</span>
          <span className="hidden text-sm text-muted md:inline">Administration</span>
          <div className="ml-auto flex items-center gap-1">
            <Notifications />
            <ThemeToggle />
            <ProfileMenu email={email} />
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 md:px-8 md:py-8"><NoRoleNotice />{children}</main>
      </div>
    </div>
  );
}

const COLLAPSE_KEY = 'vocabist-admin-sidebar';
function localStorageCollapsed(): boolean {
  try { return window.sessionStorage.getItem(COLLAPSE_KEY) === '1'; } catch { return false; }
}
function rememberCollapsed(v: boolean): void {
  try { window.sessionStorage.setItem(COLLAPSE_KEY, v ? '1' : '0'); } catch { /* ignore */ }
}
