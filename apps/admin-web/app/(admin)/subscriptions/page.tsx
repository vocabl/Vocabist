'use client';

import { useSearchParams } from 'next/navigation';
import { Suspense, useState } from 'react';
import { Crown, Search, ShieldOff } from 'lucide-react';
import { Badge, Button, Card, Field, Input, Textarea } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { UserList } from '@/types/admin2';

type History = {
  user_id: string; tier: string; pro_until: string | null; redacted: boolean;
  grants: { id?: number; created_at?: string; days?: number; pro_until?: string; reason?: string; revoked_at?: string | null; admin_id?: string }[];
  audit: { action: string; created_at: string; actor?: string; actor_type?: string; reason?: string }[];
};

function Subscriptions() {
  const params = useSearchParams();
  const { can } = useAdmin();
  const toast = useToast();
  const [term, setTerm] = useState(params.get('user') ?? '');
  const [uid, setUid] = useState<string | null>(params.get('user'));
  const search = useApi(!uid && term.trim().length >= 3 && can('users.read') ? `subs-search:${term.trim()}` : null,
    (s) => adminGet<UserList>('users', { q: term.trim(), limit: 10 }, s));
  const hist = useApi(uid ? `ent:${uid}` : null, (s) => adminGet<History>(`entitlements/${encodeURIComponent(uid!)}`, undefined, s));
  const [dialog, setDialog] = useState<'grant' | 'revoke' | null>(null);
  const [days, setDays] = useState(30);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!uid || !dialog) return;
    setBusy(true);
    try {
      if (dialog === 'grant') await adminSend('POST', 'entitlements/grant', { user_id: uid, days, reason: reason.trim() });
      else await adminSend('POST', 'entitlements/revoke', { user_id: uid, reason: reason.trim() });
      toast.show(dialog === 'grant' ? `Pro granted for ${days} days.` : 'Admin-granted Pro revoked.', 'success');
      setDialog(null);
      setReason('');
      hist.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  type G = History['grants'][number];
  const cols: Column<G>[] = [
    { key: 'c', header: 'Granted', cell: (g) => dateTime(g.created_at) },
    { key: 'd', header: 'Days', cell: (g) => g.days ?? '—' },
    { key: 'u', header: 'Pro until', cell: (g) => dateTime(g.pro_until) },
    { key: 'r', header: 'Reason', hideOnMobile: true, cell: (g) => g.reason ?? '—' },
    { key: 'by', header: 'By', hideOnMobile: true, cell: (g) => g.admin_id ?? '—' },
    { key: 's', header: 'State', cell: (g) => (g.revoked_at ? <Badge tone="danger">Revoked</Badge> : <Badge tone="success">Active</Badge>) },
  ];
  const validGrant = reason.trim().length >= 3 && days >= 1 && days <= 366;

  return (
    <>
      <PageHeader title="Subscriptions" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Subscriptions' }]}
        description="Entitlement lookup and admin Pro grants. Grants go through admin_grant_entitlement / admin_revoke_entitlement only; prices, plans and store purchases are not managed here." />
      <Card title="Find an account">
        <form className="flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); const v = term.trim(); if (v.startsWith('user_')) setUid(v); }}>
          <div className="flex-1"><label htmlFor="subs-q" className="sr-only">User ID, email or name</label>
            <Input id="subs-q" value={term} onChange={(e) => { setTerm(e.target.value); setUid(null); }} placeholder="user_…, email or name" maxLength={100} /></div>
          <Button type="submit" icon={<Search className="h-4 w-4" aria-hidden />}>Look up ID</Button>
        </form>
        {search.data && !uid ? (
          <ul className="mt-3 divide-y divide-border rounded-lg border border-border">
            {search.data.users.map((u) => (
              <li key={u.user_id}><button type="button" onClick={() => setUid(u.user_id)} className="flex w-full justify-between px-3 py-2 text-left text-sm hover:bg-surface-3">
                <span>{u.name || u.email}</span><code className="text-xs text-muted">{u.user_id}</code></button></li>))}
            {!search.data.users.length ? <li className="px-3 py-2 text-sm text-muted">No matching accounts.</li> : null}
          </ul>) : null}
      </Card>

      {uid ? (
        <div className="mt-6">
          {hist.loading && !hist.data ? <Card><LoadingRows rows={4} /></Card> : hist.error ? (
            <Card><ErrorState error={hist.error} onRetry={hist.reload} title={hist.error.status === 404 ? 'No account with this user ID' :
              hist.error.status === 501 ? 'Entitlements need the PostgreSQL backend' : undefined} /></Card>
          ) : hist.data ? (
            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Entitlement" actions={can('entitlements.grant') ? (
                <div className="flex gap-2">
                  <Button size="sm" icon={<Crown className="h-4 w-4" aria-hidden />} onClick={() => setDialog('grant')}>Grant Pro</Button>
                  <Button size="sm" variant="secondary" icon={<ShieldOff className="h-4 w-4" aria-hidden />} onClick={() => setDialog('revoke')}>Revoke</Button>
                </div>) : null}>
                <Facts items={[['User ID', <code key="u" className="break-all text-xs">{hist.data.user_id}</code>],
                  ['Current plan', <Badge key="t" tone={hist.data.tier === 'pro' ? 'accent' : 'neutral'}>{titleCase(hist.data.tier ?? 'free')}</Badge>],
                  ['Pro until', dateTime(hist.data.pro_until)]]} />
                {!can('entitlements.grant') ? <p className="mt-4 text-xs text-muted">Read-only for your role. Only billing admins and super admins can grant or revoke.</p> : null}
                {hist.data.redacted ? <p className="mt-2 text-xs text-muted">Redacted view: granting administrators are not shown.</p> : null}
              </Card>
              <Card title="Grants" className="lg:col-span-2" padded={false}>
                {hist.data.grants.length ? <DataTable caption="Grants" columns={cols.filter((c) => c.key !== 'by' || !hist.data!.redacted)} rows={hist.data.grants}
                  rowKey={(g) => String(g.id ?? g.created_at)} /> : <EmptyState title="No admin grants" />}
              </Card>
              <Card title="Entitlement history" className="lg:col-span-3">
                <Timeline entries={hist.data.audit.map((a) => ({ at: a.created_at, action: titleCase(a.action), actor: a.actor ?? a.actor_type ?? '—', reason: a.reason }))} />
              </Card>
            </div>
          ) : null}
        </div>
      ) : !can('users.read') ? <Card className="mt-6"><NotAvailable reason="Enter an exact user ID: your role cannot search accounts." /></Card> : null}

      <ConfirmDialog open={dialog === 'grant'} onClose={() => setDialog(null)} onConfirm={submit} busy={busy} confirmLabel="Grant Pro"
        confirmDisabled={!validGrant} title="Grant Pro?" description="Extends Pro for this account through admin_grant_entitlement. You will be asked to confirm your identity. Recorded with your administrator ID and the reason.">
        <div className="grid gap-4">
          <Field label="Days" htmlFor="grant-days" hint="1–366"><Input id="grant-days" type="number" min={1} max={366} value={days} onChange={(e) => setDays(Number(e.target.value))} /></Field>
          <Field label="Reason" htmlFor="grant-reason" hint="3–500 characters"><Textarea id="grant-reason" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
        </div>
      </ConfirmDialog>
      <ConfirmDialog open={dialog === 'revoke'} onClose={() => setDialog(null)} onConfirm={submit} busy={busy} danger confirmLabel="Revoke"
        confirmDisabled={reason.trim().length < 3} title="Revoke admin-granted Pro?" description="Ends admin-granted Pro now through admin_revoke_entitlement. Store purchases are not affected. You will be asked to confirm your identity.">
        <Field label="Reason" htmlFor="revoke-reason" hint="3–500 characters"><Textarea id="revoke-reason" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
      </ConfirmDialog>
    </>
  );
}

export default function SubscriptionsPage() {
  return <Suspense fallback={null}><Subscriptions /></Suspense>;
}
