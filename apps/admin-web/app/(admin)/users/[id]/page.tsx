'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { LifeBuoy, LogOut, MailCheck, KeyRound } from 'lucide-react';
import { Badge, Button, Card } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, StatCard, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { Async, ReasonDialog, SeriesChart } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateOnly, dateTime, num, titleCase } from '@/lib/client/format';
import type { BillingEvent, UserDetail } from '@/types/admin2';

export default function UserPage() {
  const { id } = useParams<{ id: string }>();
  const uid = decodeURIComponent(String(id));
  const toast = useToast();
  const { can } = useAdmin();
  const d = useApi(`user:${uid}`, (s) => adminGet<UserDetail>(`users/${encodeURIComponent(uid)}`, undefined, s));
  const billing = useApi(can('billing.read_limited') ? `billing:${uid}` : null,
    (s) => adminGet<{ events: BillingEvent[]; redacted: boolean; note: string }>(`users/${encodeURIComponent(uid)}/billing-events`, undefined, s));
  const [dialog, setDialog] = useState<'revoke' | 'reset' | 'verify' | null>(null);
  const [busy, setBusy] = useState(false);

  const act = async (path: string, body: unknown, ok: string) => {
    setBusy(true);
    try {
      const r = await adminSend<{ outcome?: string }>('POST', `users/${encodeURIComponent(uid)}/${path}`, body);
      toast.show(r.outcome ? `${ok} (${titleCase(r.outcome)})` : ok, 'success');
      setDialog(null);
      d.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The action failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const bcols: Column<BillingEvent>[] = [
    { key: 'r', header: 'Received', cell: (b) => dateTime(b.received_at) },
    { key: 'p', header: 'Provider', cell: (b) => titleCase(b.provider) },
    { key: 't', header: 'Event', cell: (b) => b.event_type ?? '—' },
    { key: 'o', header: 'Outcome', cell: (b) => titleCase(b.outcome) },
    { key: 'ref', header: 'Reference', hideOnMobile: true, cell: (b) => <code className="text-xs">{b.event_id ?? b.reference}</code> },
  ];

  return (
    <>
      <PageHeader title={d.data?.user.name || d.data?.user.email || uid}
        crumbs={[{ label: 'Users', href: '/users' }, { label: uid }]}
        description="Support view. Learning data is read-only here; no admin action changes XP, review scheduling or plans."
        actions={d.data ? (
          <>
            {d.data.can.revoke_sessions ? <Button variant="secondary" size="sm" icon={<LogOut className="h-4 w-4" aria-hidden />} onClick={() => setDialog('revoke')}>Sign out everywhere</Button> : null}
            {d.data.can.resend_verification && d.data.user.email_verified === false ? <Button variant="secondary" size="sm" icon={<MailCheck className="h-4 w-4" aria-hidden />} onClick={() => setDialog('verify')}>Resend verification</Button> : null}
            {d.data.can.password_reset ? <Button variant="secondary" size="sm" icon={<KeyRound className="h-4 w-4" aria-hidden />} onClick={() => setDialog('reset')}>Send password reset</Button> : null}
            {d.data.can.cases ? <Link href={`/support?user=${encodeURIComponent(uid)}`} className="inline-flex h-8 items-center gap-2 rounded-lg bg-brand px-3 text-sm font-medium text-on-brand"><LifeBuoy className="h-4 w-4" aria-hidden />Support case</Link> : null}
            {d.data.can.grant_pro ? <Link href={`/subscriptions?user=${encodeURIComponent(uid)}`} className="inline-flex h-8 items-center rounded-lg border border-border-strong px-3 text-sm">Entitlements</Link> : null}
          </>
        ) : null} />

      {d.loading && !d.data ? <Card><LoadingRows /></Card> : d.error ? <Card><ErrorState error={d.error} onRetry={d.reload}
        title={d.error.status === 404 ? 'No account with this user ID' : undefined} /></Card> : d.data ? (
        <div className="grid gap-6 lg:grid-cols-3">
          <Card title="Account" className="lg:col-span-1">
            <Facts items={[
              ['User ID', <code key="u" className="break-all text-xs">{d.data.user.user_id}</code>],
              ['Email', <span key="e">{d.data.user.email}{d.data.email_masked ? <span className="ml-1 text-xs text-muted">(masked)</span> : null}</span>],
              ['Registered', dateOnly(d.data.user.created_at)],
              ['Plan', <Badge key="p" tone={d.data.user.tier === 'pro' ? 'accent' : 'neutral'}>{titleCase(d.data.user.tier)}</Badge>],
              ['Pro until', dateOnly(d.data.user.pro_until)],
              ['Email', d.data.user.email_verified === false ? 'Not verified' : 'Verified'],
              ['Sign-in', d.data.user.auth_methods.map(titleCase).join(', ')],
              ['Last active', dateTime(d.data.activity?.last_active_at)],
              ['Signed-in devices', num(d.data.activity?.active_sessions)],
            ]} />
          </Card>
          <div className="grid gap-4 sm:grid-cols-2 lg:col-span-2 lg:grid-cols-4">
            <StatCard label="XP" value={num(d.data.learning.xp)} hint="Read-only" />
            <StatCard label="Streak" value={num(d.data.learning.streak)} hint="days" />
            <StatCard label="Words mastered" value={num(d.data.activity?.vocabulary.words_mastered)} hint={`${num(d.data.activity?.vocabulary.words_learning)} learning`} />
            <StatCard label="Reviews due" value={num(d.data.activity?.vocabulary.reviews_due)} hint={`${num(d.data.activity?.answers_30_days)} answers in 30 days`} />
          </div>
          <Card title="Activity (last 30 days)" className="lg:col-span-2">
            {d.data.activity ? <SeriesChart data={d.data.activity.last_30_days} label="Answers per day"
              series={[{ key: 'answers', label: 'Answers' }, { key: 'new_words', label: 'New words' }]} />
              : <NotAvailable reason="Activity could not be loaded." />}
          </Card>
          <Card title="Games">
            {d.data.activity?.games ? <Facts items={[['Sessions', num(d.data.activity.games.sessions)], ['Completed', num(d.data.activity.games.completed)],
              ['Last played', dateTime(d.data.activity.games.last_played_at)]]} />
              : <NotAvailable reason="Game history is not available (migration 037 not confirmed)." />}
          </Card>
          <Card title="Support history" className="lg:col-span-1">
            {d.data.activity?.support_history.length ? (
              <ul className="space-y-2 text-sm">{d.data.activity.support_history.map((h) => (
                <li key={`${h.event}-${h.created_at}`} className="flex justify-between gap-2"><span>{titleCase(h.event)}</span><span className="text-xs text-muted">{dateTime(h.created_at)}</span></li>))}</ul>
            ) : <EmptyState title="No account events" />}
            {d.data.support_cases?.length ? (
              <div className="mt-4 border-t border-border pt-3">
                <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">Support cases</p>
                <ul className="space-y-1 text-sm">{d.data.support_cases.map((c) => (
                  <li key={c.id}><Link className="hover:underline" href={`/support?case=${c.id}`}>{c.subject}</Link> <Badge tone={c.status === 'resolved' ? 'success' : 'warning'}>{titleCase(c.status)}</Badge></li>))}</ul>
              </div>) : null}
          </Card>
          <Card title="Billing events" className="lg:col-span-2" padded={false}>
            {!can('billing.read_limited') ? <div className="p-5"><NotAvailable reason="Your role does not include billing information." /></div> : (
              <Async state={billing} empty={(b) => !b.events.length}>
                {(b) => (<>
                  <DataTable caption="Billing events" columns={bcols} rows={b.events} rowKey={(x) => x.reference + x.received_at} />
                  <p className="px-5 pb-4 text-xs text-muted">{b.redacted ? 'Redacted for your role: provider event IDs are replaced by a reference. ' : ''}{b.note}</p>
                </>)}
              </Async>
            )}
          </Card>
        </div>
      ) : null}

      <ReasonDialog open={dialog === 'revoke'} onClose={() => setDialog(null)} busy={busy} danger confirmLabel="Sign out everywhere"
        title="Sign this account out everywhere?" description="Every session of the account ends now, on every device."
        onConfirm={(reason) => act('sessions/revoke', { reason }, 'Signed out everywhere')} />
      <ReasonDialog open={dialog === 'reset'} onClose={() => setDialog(null)} busy={busy} confirmLabel="Send reset email"
        title="Send a password reset email?" description="The normal reset email goes to the account's own address. The link is never shown to you. You will be asked to confirm your identity."
        onConfirm={(reason) => act('password-reset', { reason }, 'Password reset email requested')} />
      <ConfirmDialog open={dialog === 'verify'} onClose={() => setDialog(null)} busy={busy} confirmLabel="Resend"
        title="Resend the verification email?" description="A new verification link goes to the account's own address."
        onConfirm={() => act('verification/resend', {}, 'Verification email requested')} />
    </>
  );
}
