import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { router } from './setup';
import { mockApi } from './helpers';
import { AppShell } from '@/components/shell/AppShell';
import { ToastProvider } from '@/components/ui/Toast';
import { AdminProvider } from '@/components/shell/AdminContext';
import { LoginForm } from '@/components/auth/LoginForm';
import AdminsPage from '@/app/(admin)/admins/page';
import ExamsPage from '@/app/(admin)/exams/page';
import { adminSend } from '@/lib/client/api';
import { resetGoogleLoader } from '@/lib/client/google';

const CLIENT = '123456789012-abcdefghij0123456789.apps.googleusercontent.com';

async function accessible(container: HTMLElement) {
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } });
  const bad = r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
}

/** A stand-in for Google Identity Services: records initialize() options; the rendered button "signs in". */
function fakeGoogle() {
  const inits: Record<string, unknown>[] = [];
  let credential = 'google-id-token-1';
  const g = {
    accounts: {
      id: {
        initialize: vi.fn((o: Record<string, unknown>) => { inits.push(o); }),
        renderButton: vi.fn((el: HTMLElement) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.textContent = 'Continue with Google';
          b.onclick = () => (inits[inits.length - 1]!.callback as (r: { credential: string }) => void)({ credential });
          el.appendChild(b);
        }),
        cancel: vi.fn(), disableAutoSelect: vi.fn(),
      },
    },
  };
  window.google = g;
  return { inits, setCredential: (c: string) => { credential = c; } };
}

beforeEach(() => { resetGoogleLoader(); });
afterEach(() => { delete window.google; });

function Grant() {
  return <button type="button" onClick={() => { void adminSend('POST', 'entitlements/grant', { user_id: 'u' }).then(() => {
    document.body.dataset.result = 'granted'; }).catch(() => { document.body.dataset.result = 'refused'; }); }}>Grant</button>;
}

function shell(methods: string[], googleClientId: string | null) {
  return render(<ToastProvider><AppShell email="g@vocabist.test" roles={['billing_admin']} permissions={['entitlements.grant']}
    stepUpMethods={methods} googleClientId={googleClientId}><Grant /></AppShell></ToastProvider>);
}

describe('Google step-up (Google-only administrators)', () => {
  it('uses a fresh backend nonce per attempt, asks for auth_time, explains a refusal and retries the action', async () => {
    const google = fakeGoogle();
    let nonces = 0;
    let stepped = false;
    const calls: { url: string; body: unknown }[] = [];
    globalThis.fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
      const body = init.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, body });
      const j = (status: number, b: unknown) => new Response(JSON.stringify(b), { status, headers: { 'content-type': 'application/json' } });
      if (url.endsWith('/admin/step-up/nonce')) { nonces += 1; return j(200, { nonce: `su2.nonce-${nonces}`, expires_in: 600 }); }
      if (url.endsWith('/admin/step-up')) {
        if ((body as { id_token: string }).id_token === 'stale-token') {
          return j(403, { error: 'google_not_fresh', code: 'google_not_fresh', message: 'old' });
        }
        stepped = true;
        return j(200, { step_up_until: '2027-01-01T00:10:00Z', method: 'google' });
      }
      if (url.endsWith('/admin/entitlements/grant')) {
        return stepped ? j(200, { status: 'granted' })
          : j(403, { error: 'step_up_required', code: 'step_up_required', message: 'Confirm', permission: 'entitlements.grant' });
      }
      return j(404, {});
    }) as unknown as typeof fetch;
    delete document.body.dataset.result;
    shell(['google'], CLIENT);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    expect(within(dialog).queryByLabelText('Password')).toBeNull();                  // never asks a Google-only admin for one
    google.setCredential('stale-token');
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Continue with Google' }));
    expect(await within(dialog).findByText(/did not confirm a sign-in in the last 10 minutes/)).toBeTruthy();
    expect(document.body.dataset.result).toBeUndefined();                            // nothing claimed as done
    await waitFor(() => expect(google.inits.length).toBe(2));                        // a new button with a new nonce
    expect(google.inits.map((o) => o.nonce)).toEqual(['su2.nonce-1', 'su2.nonce-2']);
    expect(google.inits.every((o) => o.client_id === CLIENT && o.essential_claims === 'auth_time' && o.auto_select === false)).toBe(true);
    google.setCredential('fresh-token');
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Continue with Google' }));
    await waitFor(() => expect(document.body.dataset.result).toBe('granted'));
    expect(calls.filter((c) => c.url.endsWith('/admin/step-up')).map((c) => c.body)).toEqual([
      { method: 'google', id_token: 'stale-token' }, { method: 'google', id_token: 'fresh-token' }]);
    expect(calls.filter((c) => c.url.endsWith('/entitlements/grant'))).toHaveLength(2);
  });

  it('without a Google client id on this site, a Google-only admin is told nothing changed', async () => {
    mockApi([{ match: /entitlements\/grant/, status: 403, body: { error: 'step_up_required', code: 'step_up_required', message: 'x' } }]);
    shell(['google'], null);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    expect(dialog.textContent).toContain('ADMIN_WEB_GOOGLE_CLIENT_ID');
    expect(dialog.textContent).toContain('Nothing was changed');
    expect(within(dialog).queryByTestId('google-button')).toBeNull();
  });

  it('a blocked Google library shows an error and can be retried; cancelling refuses the action', async () => {
    mockApi([
      { match: /step-up\/nonce/, body: { nonce: 'su2.n', expires_in: 600 } },
      { match: /entitlements\/grant/, status: 403, body: { error: 'step_up_required', code: 'step_up_required', message: 'x' } },
    ]);
    const append = vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
      setTimeout(() => (node as HTMLScriptElement).onerror?.(new Event('error')), 0);
      return node;
    });
    delete document.body.dataset.result;
    shell(['password', 'google'], CLIENT);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    expect(within(dialog).getByLabelText('Password')).toBeTruthy();                  // both methods offered
    expect(await within(dialog).findByText(/Google sign-in could not load/)).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: 'Try again' })).toBeTruthy();
    append.mockRestore();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(document.body.dataset.result).toBe('refused'));
  });
});

describe('Google sign-in on the login page', () => {
  it('signs a Google-only administrator in with the site nonce, and sends others to /unauthorized', async () => {
    const google = fakeGoogle();
    const calls = mockApi([
      { match: /\/api\/auth\/google\/nonce$/, method: 'POST', body: { nonce: 'n'.repeat(43), expires_in: 600 } },
      { match: /\/api\/auth\/google$/, method: 'POST', body: { ok: true, email: 'g@vocabist.test' } },
    ]);
    const { container } = render(<LoginForm next="/users" notice={null} googleClientId={CLIENT} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/users'));
    expect(google.inits[0]!.nonce).toBe('n'.repeat(43));
    expect(calls.find((c) => c.url.endsWith('/api/auth/google'))!.body).toEqual({ credential: 'google-id-token-1' });
    expect(calls.find((c) => c.url.endsWith('/api/auth/google'))!.headers.get('x-vocabist-csrf')).not.toBeNull();
    await accessible(container);

    router.replace.mockClear();
    mockApi([
      { match: /\/api\/auth\/google\/nonce$/, method: 'POST', body: { nonce: 'm'.repeat(43), expires_in: 600 } },
      { match: /\/api\/auth\/google$/, method: 'POST', status: 403, body: { error: 'not_admin', message: 'No.' } },
    ]);
    await userEvent.click(screen.getByRole('button', { name: 'Continue with Google' }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/unauthorized'));
  });

  it('shows no Google option when the site has no Google client id', () => {
    render(<LoginForm next="/" notice={null} />);
    expect(screen.queryByTestId('google-button')).toBeNull();
  });
});

// ------------------------------------------------------------------------------------------- roles
function as(permissions: string[], node: ReactNode, roles = ['super_admin']) {
  return render(<ToastProvider><AdminProvider value={{ email: 'o@vocabist.test', roles, permissions, stepUpMethods: ['password'],
    configurationProblems: [] }}>{node}</AdminProvider></ToastProvider>);
}

const ADMINS = (enabled: boolean) => ({
  admins: [
    { user_id: 'u_owner', email: 'ow***@x', account_exists: true, allowlisted: true, roles: ['super_admin'], environment_roles: ['super_admin'],
      app_roles: [], app_version: 0, app_assigned_by: null, app_updated_at: null, manageable: false, manage_block: 'self_change_refused', source: 'environment' },
    { user_id: 'u_two', email: 'tw***@x', account_exists: true, allowlisted: true, roles: ['super_admin'], environment_roles: ['super_admin'],
      app_roles: [], app_version: 0, app_assigned_by: null, app_updated_at: null, manageable: false, manage_block: 'managed_in_environment', source: 'environment' },
    { user_id: 'u_sup', email: 'su***@x', account_exists: true, allowlisted: true, roles: ['analyst'], environment_roles: [],
      app_roles: ['analyst'], app_version: 2, app_assigned_by: 'u_owner', app_updated_at: null, manageable: enabled,
      manage_block: enabled ? null : 'in_app_roles_disabled', source: 'app' },
  ],
  diagnostics: { ok: true, problems: [], super_admins: 2, admins_with_roles: 2, session_max_hours: 12, role_map_version: 'rm1:x' },
  history: [{ id: 5, at: '2027-01-01T00:00:00Z', action: 'admins.roles.update', actor_user_id: 'u_owner', subject_id: 'u_sup',
    result: 'succeeded', reason: 'Cover', before: { app_roles: [] }, after: { app_roles: ['analyst'] }, details: {} }],
  management: { enabled, store: enabled ? 'ok' : 'off', can_manage: enabled,
    assignable_roles: ['platform_ops', 'content_publisher', 'content_editor', 'support', 'billing_admin', 'moderator', 'analyst'] },
  managed_in: enabled ? 'environment+app' : 'environment', note: 'Audited.',
});
const PERMS = { match: /admins\/permissions/, body: { permissions: { 'users.read': 'Search users' }, step_up: [], roles: { support: ['users.read'] } } };

describe('roles and permissions', () => {
  it('a super admin changes in-app roles with a reason and the current version; never their own or a super admin', async () => {
    const calls = mockApi([
      { match: /admins\/u_sup\/roles/, method: 'PUT', body: { user_id: 'u_sup', app_roles: ['analyst', 'support'], version: 3, changed: true } },
      PERMS, { match: /admin\/admins$/, body: ADMINS(true) },
    ]);
    const { container } = as(['admins.read', 'admins.manage'], <AdminsPage />);
    expect(await screen.findByText('In-app role management is on.')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Change roles' })).toHaveLength(1);
    expect(screen.getByText('Your own roles')).toBeTruthy();
    expect(screen.getByText('Super admin: environment only')).toBeTruthy();
    expect(screen.getByText('In-app roles of u_sup: none → analyst')).toBeTruthy();
    await accessible(container);
    await userEvent.click(screen.getByRole('button', { name: 'Change roles' }));
    const dialog = await screen.findByRole('dialog', { name: 'In-app roles of u_sup' });
    expect(within(dialog).queryByLabelText('Super Admin')).toBeNull();
    await userEvent.click(within(dialog).getByLabelText('Support'));
    const save = within(dialog).getByRole('button', { name: 'Save roles' });
    expect((save as HTMLButtonElement).disabled).toBe(true);                         // a reason is required
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'Covering support this week');
    await userEvent.click(save);
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')!.body).toEqual({ roles: ['analyst', 'support'], reason: 'Covering support this week', expected_version: 2 });
    expect(await screen.findByText(/Roles of u_sup saved/)).toBeTruthy();
  });

  it('with in-app roles off, nothing is editable and the page says where roles are set', async () => {
    mockApi([PERMS, { match: /admin\/admins$/, body: ADMINS(false) }]);
    as(['admins.read', 'admins.manage'], <AdminsPage />);
    expect(await screen.findByText(/In-app role management is off/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Change roles' })).toBeNull();
  });
});

// ------------------------------------------------------------------------------------------- exam review
const ITEM = (over: Record<string, unknown> = {}) => ({ fingerprint: 'abc123abc123abc123abc123', exam_slug: 'ssc_cgl', record_kind: 'vocab',
  section: 'Synonyms', label: 'mitigate', source_id: 'doc_s', source_title: 'SSC notice', source_type: 'editorial_practice',
  license_status: 'owned', dataset_status: 'pending_review', status: 'pending_review', version: 0, stale: false, approval_blockers: [], ...over });
const LIST = (items: unknown[]) => ({ dataset_id: 'indian_exam_content_v1', total: items.length, offset: 0, limit: 25, items,
  status_counts: { pending_review: items.length }, exams: ['ssc_cgl'], persisted: true, store: 'memory', note: 'Learners unchanged (D-15).' });
const DETAIL = (item: ReturnType<typeof ITEM>) => ({ item, content: { term: 'mitigate', definition: 'To make less severe.' }, answer_index: null,
  source: { source_id: 'doc_s', title: 'SSC notice', source_type: 'unverified_research_lead', license_status: 'reference_only',
    validation: { ok: true, issues: [], is_official_domain: false }, freshness: { needs_reverification: false, flags: [] } },
  decision: null, events: [], allowed_transitions: ['approved', 'archived', 'needs_correction', 'rejected'], persisted: true,
  learner_visibility: 'Learner-facing exam content is unchanged (D-15).' });

describe('exam review', () => {
  it('approves through the persisted decision route with a reason and version only, and is accessible', async () => {
    const calls = mockApi([
      { match: /exams\/review\/items\/abc123abc123abc123abc123\/decision/, method: 'POST', body: { item: ITEM({ status: 'approved', version: 1 }), persisted: true } },
      { match: /exams\/review\/items\/abc123abc123abc123abc123$/, body: DETAIL(ITEM()) },
      { match: /exams\/review\/items/, body: LIST([ITEM()]) },
    ]);
    const { container } = as(['content.read', 'exams.review'], <ExamsPage />, ['content_publisher']);
    expect(await screen.findByText('mitigate')).toBeTruthy();
    await accessible(container);
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog', { name: 'Exam item review' });
    expect(await within(dialog).findByText('Learner-facing exam content is unchanged (D-15).')).toBeTruthy();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    const confirm = await screen.findByRole('dialog', { name: 'Approved?' });
    await userEvent.type(within(confirm).getByLabelText('Reason'), 'Checked against the syllabus');
    await userEvent.click(within(confirm).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    const body = calls.find((c) => c.method === 'POST')!.body as Record<string, unknown>;
    expect(body).toEqual({ to_status: 'approved', reason: 'Checked against the syllabus', expected_version: 0 });
    expect(await screen.findByText('Saved: Approved.')).toBeTruthy();
  });

  it('an item the server would refuse cannot be approved, and a reader sees no decision buttons', async () => {
    const blocked = ITEM({ source_type: 'ai_generated_practice', approval_blockers: ['source_type_cannot_be_approved_as_verified'] });
    mockApi([
      { match: /exams\/review\/items\/abc123abc123abc123abc123$/, body: DETAIL(blocked) },
      { match: /exams\/review\/items/, body: LIST([blocked]) },
    ]);
    as(['content.read', 'exams.review'], <ExamsPage />, ['content_publisher']);
    await userEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog', { name: 'Exam item review' });
    expect(await within(dialog).findByText('AI practice or an unverified lead cannot be approved')).toBeTruthy();
    expect((within(dialog).getByRole('button', { name: 'Approve' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('a content reader without exams.review can open an item but not decide', async () => {
    mockApi([
      { match: /exams\/review\/items\/abc123abc123abc123abc123$/, body: DETAIL(ITEM()) },
      { match: /exams\/review\/items/, body: LIST([ITEM()]) },
    ]);
    as(['content.read'], <ExamsPage />, ['analyst']);
    await userEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog', { name: 'Exam item review' });
    expect(await within(dialog).findByText(/can read exam content but not decide/)).toBeTruthy();
    expect(within(dialog).queryByRole('button', { name: 'Approve' })).toBeNull();
  });

  it('shows the empty state and the storage notice honestly', async () => {
    mockApi([{ match: /exams\/review\/items/, body: { ...LIST([]), persisted: false } }]);
    as(['content.read'], <ExamsPage />, ['analyst']);
    expect(await screen.findByText('Nothing to show yet')).toBeTruthy();
  });
});

// ------------------------------------------------------------------------------------------- nested dialogs
describe('dialogs opened from dialogs (step-up from a reason dialog)', () => {
  it('the newer dialog is above the older one and Escape closes only the newer', async () => {
    const { Dialog } = await import('@/components/ui/Dialog');
    const { useState } = await import('react');
    const closeOuter = vi.fn();
    const closeInner = vi.fn();
    function Both() {
      const [inner, setInner] = useState(false);
      return (<Dialog open onClose={closeOuter} title="Outer">
        <button type="button" onClick={() => setInner(true)}>Open inner</button>
        <Dialog open={inner} onClose={() => { closeInner(); setInner(false); }} title="Inner"><button type="button">Inner action</button></Dialog>
      </Dialog>);
    }
    render(<Both />);
    await userEvent.click(screen.getByRole('button', { name: 'Open inner' }));
    const outer = screen.getByRole('dialog', { name: 'Outer' });
    const inner = screen.getByRole('dialog', { name: 'Inner' });
    // both are portalled to <body>; the later one comes later in the document, so it paints on top
    expect(outer.compareDocumentPosition(inner) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(outer.contains(inner)).toBe(false);
    await userEvent.keyboard('{Escape}');
    expect(closeInner).toHaveBeenCalledTimes(1);
    expect(closeOuter).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog', { name: 'Inner' })).toBeNull();
    expect(screen.getByRole('dialog', { name: 'Outer' })).toBeTruthy();
  });
});
