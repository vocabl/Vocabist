'use client';

import { ShieldCheck } from 'lucide-react';
import { Badge, Card, HealthBadge } from '@/components/ui/primitives';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import { NotAvailable } from '@/components/ui/states';
import { Async, Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { adminGet } from '@/lib/client/api';
import { titleCase } from '@/lib/client/format';
import type { AdminsInfo, PermissionCatalogue } from '@/types/admin2';

const ROLE_ORDER = ['super_admin', 'platform_ops', 'content_publisher', 'content_editor', 'support', 'billing_admin', 'moderator', 'analyst'];

export default function AdminsPage() {
  const { can, roles } = useAdmin();
  const info = useApi(can('admins.read') ? 'admins' : null, (s) => adminGet<AdminsInfo>('admins', undefined, s));
  const cat = useApi('perms', (s) => adminGet<PermissionCatalogue>('admins/permissions', undefined, s));

  type A = AdminsInfo['admins'][number];
  const cols: Column<A>[] = [
    { key: 'u', header: 'Administrator', cell: (a) => (<div><code className="text-xs">{a.user_id}</code><p className="text-xs text-muted">{a.email ?? (a.account_exists ? '' : 'No account with this ID')}</p></div>) },
    { key: 'r', header: 'Roles', cell: (a) => a.roles.map((r) => <Badge key={r} tone={r === 'super_admin' ? 'accent' : 'neutral'} className="mr-1">{titleCase(r)}</Badge>) },
    { key: 's', header: 'Managed in', hideOnMobile: true, cell: (a) => titleCase(a.source) },
  ];

  return (
    <>
      <PageHeader title="Admins and roles" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Admins and roles' }]}
        description="Roles are assigned in the hosting environment (ADMIN_ROLES) and enforced by the backend on every request. They cannot be changed from this site." />
      <div className="grid gap-6 lg:grid-cols-3">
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
                <Timeline entries={d.history.filter((h) => h.action === 'roles.changed').map((h) => ({
                  at: h.at, action: `${h.subject_id}: ${(h.before?.roles ?? []).join('+') || 'none'} → ${(h.after?.roles ?? []).join('+') || 'none'}`,
                  actor: 'environment' }))} />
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
                        {ROLE_ORDER.map((r) => <td key={r} className="px-2 py-1.5 text-center">{c.roles[r]?.includes(p) ? <span aria-label="allowed">✔</span> : <span className="text-muted" aria-label="not allowed">·</span>}</td>)}
                      </tr>))}
                  </tbody>
                </table>
              </div>)}
          </Async>
        </Card>
      </div>
    </>
  );
}
