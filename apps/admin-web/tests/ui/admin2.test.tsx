import { describe, expect, it } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { nav } from './setup';
import { mockApi } from './helpers';
import { ToastProvider } from '@/components/ui/Toast';
import { AdminProvider } from '@/components/shell/AdminContext';
import UsersPage from '@/app/(admin)/users/page';
import UserPage from '@/app/(admin)/users/[id]/page';
import FlagsPage from '@/app/(admin)/flags/page';
import AnnouncementsPage from '@/app/(admin)/announcements/page';
import SubscriptionsPage from '@/app/(admin)/subscriptions/page';
import AuditPage from '@/app/(admin)/audit/page';
import AdminsPage from '@/app/(admin)/admins/page';
import GamesPage from '@/app/(admin)/games/page';

function as(permissions: string[], node: ReactNode, roles = ['support']) {
  return render(<ToastProvider><AdminProvider value={{ email: 'a@vocabist.test', roles, permissions, stepUpMethods: ['password'],
    configurationProblems: [] }}>{node}</AdminProvider></ToastProvider>);
}

/** No serious or critical accessibility violation (jsdom cannot check colour contrast). */
async function accessible(container: HTMLElement) {
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } });
  const bad = r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
}

const USER = { user_id: 'user_abc123', email: 'le***@example.test', name: null, created_at: '2026-12-01T00:00:00Z', tier: 'free',
  pro_until: null, email_verified: false, onboarded: true, auth_methods: ['password'] };

describe('users', () => {
  it('needs three characters, shows masked results, never a secret, and is accessible', async () => {
    const calls = mockApi([{ match: /admin\/users\?/, body: { total: 1, users: [USER], email_masked: true } }]);
    const { container } = as(['users.read'], <UsersPage />);
    await userEvent.type(screen.getByLabelText('Search users'), 'le');
    expect(await screen.findByText('Type at least 3 characters.')).toBeTruthy();
    await userEvent.type(screen.getByLabelText('Search users'), 'a');
    expect((await screen.findAllByText('le***@example.test')).length).toBeGreaterThan(0);
    expect(screen.getByText('Email addresses are masked for your role.')).toBeTruthy();
    expect(calls.some((c) => c.url.includes('q=lea'))).toBe(true);
    expect(container.textContent).not.toMatch(/password_hash|\$2[aby]\$|h1:[0-9a-f]/);
    await accessible(container);
  });

  it('an account page offers only the actions the backend allows, and a reset needs a reason', async () => {
    nav.routeParams = { id: 'user_abc123' };
    const calls = mockApi([
      { match: /users\/user_abc123\/password-reset/, method: 'POST', body: { user_id: 'user_abc123', outcome: 'sent' } },
      { match: /users\/user_abc123\/billing-events/, body: { events: [], redacted: true, note: 'No card data.' } },
      { match: /users\/user_abc123$/, body: { user: USER, email_masked: true, learning: { xp: 120, streak: 3, read_only: true },
        activity: { last_active_at: null, active_sessions: 1, answers_30_days: 4, last_30_days: [], support_history: [],
          vocabulary: { words_started: 2, words_learning: 1, words_mastered: 1, reviews_due: 0 }, games: null }, support_cases: [],
        can: { revoke_sessions: true, resend_verification: true, password_reset: true, billing: true, grant_pro: false, cases: true } } },
    ]);
    const { container } = as(['users.read', 'billing.read_limited', 'support.reset'], <UserPage />);
    expect(await screen.findByRole('button', { name: 'Send password reset' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Entitlements' })).toBeNull();          // support cannot grant Pro
    expect(screen.getByRole('button', { name: 'Resend verification' })).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Send password reset' }));
    const dialog = screen.getByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Send reset email' });
    expect((confirm as HTMLButtonElement).disabled).toBe(true);
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'cannot sign in');
    await userEvent.click(confirm);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/password-reset') && (c.body as { reason: string }).reason === 'cannot sign in')).toBe(true));
    await accessible(container);
  });
});

describe('subscriptions', () => {
  it('is read-only without the grant permission', async () => {
    nav.params = new URLSearchParams('user=user_abc123');
    mockApi([{ match: /entitlements\/user_abc123/, body: { user_id: 'user_abc123', tier: 'free', pro_until: null, redacted: true, grants: [], audit: [] } }]);
    as(['users.read', 'billing.read_limited'], <SubscriptionsPage />);
    expect(await screen.findByText(/Read-only for your role/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Grant Pro' })).toBeNull();
    nav.params = new URLSearchParams();
  });
});

describe('feature flags', () => {
  const FLAGS = { store_available: true, note: '', flags: [
    { key: 'learner_announcements', enabled: false, rollout_percent: 100, platforms: [], version: 0, updated_by: null, updated_at: null, stored: false,
      description: 'Show announcements', default: false, privileged: false, scope: 'learner' },
    { key: 'admin_readonly_mode', enabled: false, rollout_percent: 100, platforms: [], version: 0, updated_by: null, updated_at: null, stored: false,
      description: 'Incident control', default: false, privileged: true, scope: 'admin' }] };

  it('privileged flags are super-admin only; a change sends the version and a reason', async () => {
    const calls = mockApi([{ match: /admin\/flags\/learner_announcements/, method: 'PUT', body: FLAGS.flags[0] },
      { match: /admin\/flags/, body: FLAGS }]);
    const { container } = as(['flags.read', 'flags.manage'], <FlagsPage />, ['platform_ops']);
    expect(await screen.findByText('Super admin only')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    await userEvent.type(within(screen.getByRole('dialog')).getByLabelText('Reason'), 'launch banner');
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    const put = calls.find((c) => c.method === 'PUT')!;
    expect(put.body).toMatchObject({ enabled: true, expected_version: 0, reason: 'launch banner' });
    await accessible(container);
  });
});

describe('announcements', () => {
  it('editors draft but cannot publish or schedule', async () => {
    mockApi([{ match: /admin\/announcements/, body: { announcements: [{ id: 'ann_0000000000000001', title: 'Drills', body: 'New drills', audience: 'all',
      platforms: [], status: 'DRAFT', starts_at: null, ends_at: null, version: 1, created_by: 'u', updated_by: 'u', scheduled_by: null,
      published_by: null, created_at: '2027-01-01T00:00:00Z', updated_at: '2027-01-01T00:00:00Z' }] } }]);
    const { container } = as(['announcements.read', 'announcements.draft'], <AnnouncementsPage />, ['content_editor']);
    expect(await screen.findByRole('button', { name: 'Edit' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Publish' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Schedule' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'New draft' }));
    expect(screen.getByLabelText('Preview as a learner sees it')).toBeTruthy();
    await accessible(container);
  });

  it('is not offered to roles without it', () => {
    mockApi([]);
    as(['users.read'], <AnnouncementsPage />);
    expect(screen.getByText('Your role does not include announcements.')).toBeTruthy();
  });
});

describe('audit and roles', () => {
  it('lists recorded entries with filters', async () => {
    const calls = mockApi([{ match: /admin\/audit/, body: { entries: [{ source: 'admin', source_id: '1', at: '2027-01-01T00:00:00Z', actor: 'u_sup',
      action: 'support.case.open', subject_type: 'support_case', subject_id: 'case_1', result: 'succeeded', reason: null, details: {} }],
      sources: ['support'], note: 'Only recorded actions appear.' } }]);
    const { container } = as(['audit.read'], <AuditPage />);
    expect(await screen.findByText('support.case.open')).toBeTruthy();
    await userEvent.type(screen.getByLabelText('Action prefix'), 'support.');
    await waitFor(() => expect(calls.some((c) => c.url.includes('action=support.'))).toBe(true));
    await accessible(container);
  });

  it('the role map is super-admin only and never editable', async () => {
    mockApi([{ match: /admins\/permissions/, body: { permissions: { 'users.read': 'Search users' }, step_up: [], roles: { support: ['users.read'] } } }]);
    as(['dashboard.read'], <AdminsPage />);
    expect(await screen.findByText('Only super admins can see the role map.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /assign|edit|add/i })).toBeNull();
  });
});

describe('games', () => {
  it('shows the zero-XP policy and hides the answer preview from roles without it', async () => {
    mockApi([
      { match: /games\/catalogue/, body: { games: [{ id: 'guess_the_image', name: 'Guess the Image', category: 'Visual', availability: 'available',
        difficulty_levels: ['easy'] }], xp_policy: { note: 'Games award no XP and never change review scheduling.' } } },
      { match: /games\/health/, body: { word_source: 'published_words', games: [{ game_id: 'guess_the_image', ok: true, items: 8 }] } },
      { match: /admin\/metrics/, body: { games: { available: false }, daily: [] } },
    ]);
    as(['games.read'], <GamesPage />, ['analyst']);
    expect(await screen.findByText('Games award no XP and never change review scheduling.')).toBeTruthy();
    expect(await screen.findByText('Builds')).toBeTruthy();
    await userEvent.click(screen.getByRole('tab', { name: 'Daily Treasure Hunt' }));
    expect(screen.getByText(/Previewing reveals the answers/)).toBeTruthy();
  });
});
