'use client';

import { useState } from 'react';
import { Check, ShieldCheck } from 'lucide-react';
import { Badge, Button, Card, Checkbox, HealthBadge } from '@/components/ui/primitives';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import { NotAvailable } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { Async, ReasonDialog, Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { titleCase } from '@/lib/client/format';
import type { AdminRow, AdminsInfo, PermissionCatalogue, RoleHistory } from '@/types/admin2';

const ROLE_ORDER = ['super_admin', 'platform_ops', 'content_publisher', 'content_editor', 'support', 'billing_admin', 'moderator', 'analyst'];

const BLOCK_TEXT: Record<string, string> = {
  self_change_refused: 'Your own roles',
  managed_in_environment: 'Super admin: environment only',
  not_allowlisted: 'Not in ADMIN_EMAILS / ADMIN_USER_IDS',
  no_account: 'No account',
  in_app_roles_disabled: 'Environment only',
  permission_required: 'Read-only',
};

function historyEntry(h: RoleHistory) {
  if (h.action === 'admins.roles.update') {
    const b = (h.before?.app_roles ?? []).join('+') || 'none';
    const a = (h.after?.app_roles ?? []).join('+') || 'none';
    return { at: h.at, action: `In-app roles of ${h.subject_id}: ${b} → ${a}`, actor: h.actor_user_id, result: h.result, reason: h.reason };
  }
  return { at: h.at, action: `${h.subject_id}: ${(h.before?.roles ?? []).join('+') || 'none'} → ${(h.after?.roles ?? []).join('+') || 'none'}`,
    actor: 'environment (observed)', result: h.result };
}

export default function AdminsPage() {
  const { can, roles } = useAdmin();
  const toast = useToast();
  const info = useApi(can('admins.read') ? 'admins' : null, (s) => adminGet<AdminsInfo>('admins', undefined, s));
  const cat = useApi('perms', (s) => adminGet<PermissionCatalogue>('admins/permissions', undefined, s));
  const [edit, setEdit] = useState<AdminRow | null>(null);
  const [draft, setDraft] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const mgmt = info.data?.management;
  const start = (a: AdminRow) => { setEdit(a); setDraft(a.app_roles); };
  const save = async (reason: string) => {
    if (!edit) return;
    setBusy(true);
    try {
      const r = await adminSend<{ changed: boolean }>('PUT', `admins/${encodeURIComponent(edit.user_id)}/roles`,
        { roles: draft, reason, expected_version: edit.app_version });
      toast.show(r.changed ? `Roles of ${edit.user_id} saved. Confirm your identity again before the next sensitive action.`
        : 'Nothing changed.', 'success');
      setEdit(null);
      info.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The change failed. Nothing was saved.', 'error');
      if (e instanceof ApiError && e.status === 409) { setEdit(null); info.reload(); }
    } finally { setBusy(false); }
  };

  const cols: Column<AdminRow>[] = [
    { key: 'u', header: 'Administrator', cell: (a) => (<div><code className="text-xs">{a.user_id}</code>
      <p className="text-xs text-muted">{a.email ?? (a.account_exists ? '' : 'No account with this ID')}{a.account_exists && !a.allowlisted ? ' · not allowlisted' : ''}</p>
      <p className="text-xs text-ink-2 md:hidden">{[...a.environment_roles.map((r) => `${titleCase(r)} (environment)`), ...a.app_roles.map((r) => `${titleCase(r)} (in-app)`)].join(', ') || 'No role'}</p></div>) },
    { key: 'e', header: 'Environment roles', hideOnMobile: true, cell: (a) => a.environment_roles.length
      ? a.environment_roles.map((r) => <Badge key={r} tone={r === 'super_admin' ? 'accent' : 'neutral'} className="mr-1">{titleCase(r)}</Badge>)
      : <span className="text-xs text-muted">None</span> },
    { key: 'a', header: 'In-app roles', hideOnMobile: true, cell: (a) => a.app_roles.length
      ? a.app_roles.map((r) => <Badge key={r} tone="success" className="mr-1">{titleCase(r)}</Badge>)
      : <span className="text-xs text-muted">None</span> },
    { key: 'm', header: '', cell: (a) => (mgmt?.can_manage && a.manageable
      ? <Button size="sm" variant="secondary" icon={<ShieldCheck className="h-4 w-4" aria-hidden />} onClick={() => start(a)}>Change roles</Button>
      : <span className="text-xs text-muted">{BLOCK_TEXT[a.manage_block ?? ''] ?? ''}</span>) },
  ];

  return (
    <>
      <PageHeader title="Admins and roles" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Admins and roles' }]}
        description="The backend enforces roles on every request. super_admin and ADMIN_ROLES entries are set in the hosting environment; a super admin can add other roles here when in-app role management is switched on." />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3 [&>*]:min-w-0">
        <Card title="Your access">
          <p className="text-sm">{roles.length ? roles.map(titleCase).join(', ') : 'No role assigned'}</p>
          <p className="mt-2 text-xs text-muted">Actions marked with a shield need you to confirm your identity first.</p>
        </Card>
        <Card title="Role configuration" className="lg:col-span-2">
          {!can('admins.read') ? <NotAvailable reason="Only super admins can see the role map." /> : (
            <Async state={info}>
              {(d) => (
                <div className="space-y-3">
                  <HealthBadge state={d.diagnostics.ok ? 'ok' : 'bad'} okText="Configuration complete" badText="Needs attention" />
                  {d.diagnostics.problems.length ? <ul className="list-disc space-y-1 pl-5 text-sm text-ink-2">{d.diagnostics.problems.map((p) => <li key={p}>{p}</li>)}</ul> : null}
                  <p className="text-xs text-muted">{d.diagnostics.super_admins} super admin(s) · admin sessions end after {d.diagnostics.session_max_hours} hours · role map {d.diagnostics.role_map_version}</p>
                  <p className="text-sm" role="status">
                    {d.management.enabled
                      ? d.management.store === 'ok' ? 'In-app role management is on.'
                        : 'In-app role management is on, but its storage (migration 047) is unavailable: only environment roles apply and nothing can be changed here.'
                      : 'In-app role management is off (ADMIN_IN_APP_ROLES). Roles are changed in the hosting environment only.'}
                  </p>
                </div>)}
            </Async>
          )}
        </Card>
        {can('admins.read') ? (
          <>
            <Card title="Administrators" className="lg:col-span-2" padded={false}>
              <Async state={info}>{(d) => <DataTable caption="Administrators" columns={cols} rows={d.admins} rowKey={(a) => a.user_id} />}</Async>
            </Card>
            <Card title="Role changes">
              <Async state={info}>{(d) => (<>
                <Timeline entries={d.history.filter((h) => h.result !== 'requested' && h.action !== 'roles.snapshot').slice(0, 25).map(historyEntry)} />
                <p className="mt-3 text-xs text-muted">{d.note}</p></>)}
              </Async>
            </Card>
          </>) : null}
        <Card title="Permissions by role" className="lg:col-span-3" padded={false}>
          <Async state={cat}>
            {(c) => (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <caption className="sr-only">Permissions by role</caption>
                  <thead><tr className="border-b border-border"><th scope="col" className="px-4 py-2 font-medium">Permission</th>
                    {ROLE_ORDER.map((r) => <th key={r} scope="col" className="px-2 py-2 font-medium">{titleCase(r)}</th>)}</tr></thead>
                  <tbody>
                    {Object.entries(c.permissions).map(([p, desc]) => (
                      <tr key={p} className="border-b border-border/60">
                        <th scope="row" className="px-4 py-1.5 font-normal"><code>{p}</code>{c.step_up.includes(p) ? <ShieldCheck className="ml-1 inline h-3.5 w-3.5 text-accent" aria-label="needs re-authentication" /> : null}
                          <span className="block text-muted">{desc}</span></th>
                        {ROLE_ORDER.map((r) => <td key={r} className="px-2 py-1.5 text-center">{c.roles[r]?.includes(p) ? <Check className="mx-auto h-3.5 w-3.5 text-success" aria-label="allowed" role="img" /> : <span className="text-muted" aria-label="not allowed">·</span>}</td>)}
                      </tr>))}
                  </tbody>
                </table>
              </div>)}
          </Async>
        </Card>
      </div>
      <ReasonDialog open={!!edit} onClose={() => setEdit(null)} onConfirm={save} busy={busy} danger
        confirmLabel="Save roles" title={`In-app roles of ${edit?.user_id ?? ''}`}
        description="You will be asked to confirm your identity. The change applies on the administrator's next request, ends every step-up confirmation, and is audited with your reason. Environment roles are not affected.">
        {edit ? (
          <fieldset>
            <legend className="text-sm font-medium text-ink">Roles added in the app</legend>
            {edit.environment_roles.length ? <p className="mt-1 text-xs text-muted">From the environment (unchanged): {edit.environment_roles.map(titleCase).join(', ')}</p> : null}
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {(mgmt?.assignable_roles ?? []).map((r) => (
                <Checkbox key={r} id={`role-${r}`} checked={draft.includes(r)} label={titleCase(r)}
                  onChange={(v) => setDraft(v ? [...draft, r] : draft.filter((x) => x !== r))} />))}
            </div>
            <p className="mt-2 text-xs text-muted">Super admin cannot be assigned here. Leave every box empty to remove all in-app roles.</p>
          </fieldset>) : null}
      </ReasonDialog>
    </>
  );
}
