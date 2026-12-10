'use client';

import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Crown, Search, ShieldOff } from 'lucide-react';
import { Badge, Button, Card, Field, Input, Textarea } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { EntitlementHistory } from '@/types/api';

const MISSING = 'The backend has no admin endpoint to list or search users, or to read their learning activity (see docs/ADMIN_WEB_ARCHITECTURE.md).';

const grantSchema = z.object({
  days: z.number({ error: 'Enter a number of days.' }).int('Whole days only.').min(1, '1–366 days.').max(366, '1–366 days.'),
  reason: z.string().trim().min(3, 'A reason of at least 3 characters is required.').max(500),
});
type GrantValues = z.infer<typeof grantSchema>;

export default function UsersPage() {
  const [input, setInput] = useState('');
  const [userId, setUserId] = useState<string | null>(null);
  const hist = useApi(userId ? `ent:${userId}` : null, (s) => adminGet<EntitlementHistory>(`entitlements/${encodeURIComponent(userId!)}`, undefined, s));

  return (
    <>
      <PageHeader title="Users" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Users' }]}
        description="Subscription status and Pro grants for one account, using the existing entitlement endpoints." />

      <Card title="Look up an account">
        <form className="flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); const v = input.trim(); if (v) setUserId(v); }}>
          <div className="flex-1">
            <label htmlFor="uid" className="sr-only">User ID</label>
            <Input id="uid" value={input} onChange={(e) => setInput(e.target.value)} placeholder="User ID (for example user_3f2a…)" maxLength={200} />
          </div>
          <Button type="submit" icon={<Search className="h-4 w-4" aria-hidden />}>Look up</Button>
        </form>
        <p className="mt-2 text-xs text-muted">The backend looks accounts up by user ID only. Search by email is not available.</p>
      </Card>

      {userId ? (
        <div className="mt-6">
          {hist.loading ? <Card><LoadingRows rows={4} /></Card> : hist.error ? (
            <Card><ErrorState error={hist.error} onRetry={hist.reload} title={hist.error.status === 404 ? 'No account with this user ID' :
              hist.error.status === 501 ? 'Entitlements need the PostgreSQL backend' : 'This could not be loaded'} /></Card>
          ) : hist.data ? <Account h={hist.data} onChanged={hist.reload} /> : null}
        </div>
      ) : null}

      <Card title="Not available yet" className="mt-6">
        <div className="space-y-3">
          {['Browse and search users', 'Account creation date and status', 'Learning activity and progress', 'Words learned and practice history',
            'Profile information'].map((m) => (
            <div key={m}><p className="text-sm font-medium text-ink">{m}</p><NotAvailable reason={MISSING} /></div>
          ))}
        </div>
      </Card>
    </>
  );
}

function Account({ h, onChanged }: { h: EntitlementHistory; onChanged: () => void }) {
  const toast = useToast();
  const [dialog, setDialog] = useState<'grant' | 'revoke' | null>(null);
  const [revokeReason, setRevokeReason] = useState('');
  const [busy, setBusy] = useState(false);
  const form = useForm<GrantValues>({ resolver: zodResolver(grantSchema), defaultValues: { days: 30, reason: '' } });
  const pro = h.tier === 'pro';

  const grant = form.handleSubmit(async (v) => {
    setBusy(true);
    try {
      await adminSend('POST', 'entitlements/grant', { user_id: h.user_id, days: v.days, reason: v.reason });
      toast.show(`Pro granted for ${v.days} days.`, 'success');
      setDialog(null);
      form.reset({ days: 30, reason: '' });
      onChanged();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The grant failed.', 'error');
    } finally {
      setBusy(false);
    }
  });

  const revoke = async () => {
    setBusy(true);
    try {
      await adminSend('POST', 'entitlements/revoke', { user_id: h.user_id, reason: revokeReason.trim() });
      toast.show('Pro grant revoked.', 'success');
      setDialog(null);
      setRevokeReason('');
      onChanged();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The revocation failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  type G = EntitlementHistory['grants'][number];
  const cols: Column<G>[] = [
    { key: 'created', header: 'Granted', cell: (g) => dateTime(g.created_at as string | undefined) },
    { key: 'days', header: 'Days', cell: (g) => (g.days ?? '—') as number | string },
    { key: 'until', header: 'Pro until', cell: (g) => dateTime(g.pro_until as string | undefined) },
    { key: 'reason', header: 'Reason', hideOnMobile: true, cell: (g) => (g.reason as string | undefined) ?? '—' },
    { key: 'revoked', header: 'State', cell: (g) => (g.revoked_at ? <Badge tone="danger">Revoked</Badge> : <Badge tone="success">Active</Badge>) },
  ];

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card title="Subscription" actions={<div className="flex gap-2">
        <Button size="sm" icon={<Crown className="h-4 w-4" aria-hidden />} onClick={() => setDialog('grant')}>Grant Pro</Button>
        <Button size="sm" variant="secondary" icon={<ShieldOff className="h-4 w-4" aria-hidden />} onClick={() => setDialog('revoke')}>Revoke</Button>
      </div>}>
        <Facts items={[['User ID', <code key="u" className="break-all text-xs">{h.user_id}</code>],
          ['Plan', <Badge key="t" tone={pro ? 'accent' : 'neutral'}>{titleCase(h.tier ?? 'free')}</Badge>], ['Pro until', dateTime(h.pro_until)]]} />
        <p className="mt-4 text-xs text-muted">Grants are admin-issued Pro periods. Store purchases are managed by the payment provider, not here.</p>
      </Card>
      <Card title="Grant history" className="lg:col-span-2" padded={false}>
        {h.grants.length ? <DataTable caption="Grants" columns={cols} rows={h.grants} rowKey={(g) => String(g.id ?? g.created_at)} />
          : <EmptyState title="No grants" description="This account has never been granted Pro by an administrator." />}
      </Card>

      <ConfirmDialog open={dialog === 'grant'} onClose={() => setDialog(null)} onConfirm={grant} busy={busy} confirmLabel="Grant Pro"
        title="Grant Pro" description="Extends Pro for this account. Recorded with your administrator ID and the reason.">
        <div className="grid gap-4">
          <Field label="Days" htmlFor="days" error={form.formState.errors.days?.message}><Input id="days" type="number" min={1} max={366} {...form.register('days', { valueAsNumber: true })} /></Field>
          <Field label="Reason" htmlFor="greason" error={form.formState.errors.reason?.message}><Textarea id="greason" maxLength={500} {...form.register('reason')} /></Field>
        </div>
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'revoke'} onClose={() => setDialog(null)} onConfirm={revoke} busy={busy} danger confirmLabel="Revoke"
        confirmDisabled={revokeReason.trim().length < 3} title="Revoke Pro grants?"
        description="Ends admin-granted Pro for this account now. Recorded with your administrator ID and the reason.">
        <Field label="Reason" htmlFor="rreason" hint="At least 3 characters."><Textarea id="rreason" value={revokeReason} onChange={(e) => setRevokeReason(e.target.value)} maxLength={500} /></Field>
      </ConfirmDialog>
    </div>
  );
}
