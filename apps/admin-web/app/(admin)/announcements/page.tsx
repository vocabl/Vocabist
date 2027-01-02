'use client';

import { useState } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Card, Field, Input, Select, Textarea } from '@/components/ui/primitives';
import { DataTable, PageHeader, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { Dialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { ReasonDialog } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { Announcement } from '@/types/admin2';

type Status = Announcement['status'];
type Draft = { title: string; body: string; audience: 'all' | 'free' | 'pro'; starts_at: string; ends_at: string };
const EMPTY: Draft = { title: '', body: '', audience: 'all', starts_at: '', ends_at: '' };
const TONE: Record<Status, 'neutral' | 'warning' | 'success' | 'danger'> = { DRAFT: 'neutral', SCHEDULED: 'warning', PUBLISHED: 'success', ARCHIVED: 'danger' };

// Times are entered and shown in UTC, like every other time the backend records.
function toIso(local: string): string | null { return local ? new Date(`${local}:00Z`).toISOString() : null; }
function toLocal(iso: string | null): string { return iso ? new Date(iso).toISOString().slice(0, 16) : ''; }

function Preview({ a }: { a: Pick<Announcement, 'title' | 'body'> }) {
  return (
    <div className="rounded-xl border border-border bg-surface-3 p-4" aria-label="Preview as a learner sees it">
      <p className="text-xs uppercase tracking-wide text-muted">Preview</p>
      <p className="mt-1 font-display text-lg font-semibold text-ink">{a.title || 'Title'}</p>
      <p className="mt-1 whitespace-pre-wrap text-sm text-ink-2">{a.body || 'Body text'}</p>
    </div>
  );
}

export default function AnnouncementsPage() {
  const { can } = useAdmin();
  const toast = useToast();
  const [status, setStatus] = useState<Status>('DRAFT');
  const list = useApi(can('announcements.read') ? `ann:${status}` : null, (s) => adminGet<{ announcements: Announcement[] }>('announcements', { status }, s));
  const [editing, setEditing] = useState<Announcement | 'new' | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [action, setAction] = useState<{ a: Announcement; kind: 'schedule' | 'publish' | 'unpublish' } | null>(null);
  const [scheduleAt, setScheduleAt] = useState('');
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast.show(ok, 'success'); setEditing(null); setAction(null); list.reload(); }
    catch (e) { toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error'); }
    finally { setBusy(false); }
  };
  const openEditor = (a: Announcement | 'new') => {
    setEditing(a);
    setDraft(a === 'new' ? EMPTY : { title: a.title, body: a.body, audience: a.audience, starts_at: toLocal(a.starts_at), ends_at: toLocal(a.ends_at) });
  };
  const saveDraft = () => {
    const body = { title: draft.title, body: draft.body, audience: draft.audience, starts_at: toIso(draft.starts_at), ends_at: toIso(draft.ends_at) };
    return editing === 'new' ? run(() => adminSend('POST', 'announcements', body), 'Draft saved')
      : run(() => adminSend('PATCH', `announcements/${(editing as Announcement).id}`, { ...body, expected_version: (editing as Announcement).version }), 'Draft updated');
  };

  const cols: Column<Announcement>[] = [
    { key: 't', header: 'Announcement', cell: (a) => (<div><p className="font-medium text-ink">{a.title}</p><p className="line-clamp-1 text-xs text-muted">{a.body}</p></div>) },
    { key: 'au', header: 'Audience', hideOnMobile: true, cell: (a) => titleCase(a.audience) },
    { key: 's', header: 'Status', cell: (a) => <Badge tone={TONE[a.status]}>{titleCase(a.status)}</Badge> },
    { key: 'w', header: 'Window', hideOnMobile: true, cell: (a) => `${a.starts_at ? dateTime(a.starts_at) : 'now'} → ${a.ends_at ? dateTime(a.ends_at) : 'no end'}` },
    { key: 'x', header: '', cell: (a) => (
      <div className="flex flex-wrap justify-end gap-1">
        {a.status === 'DRAFT' && can('announcements.draft') ? <Button size="sm" variant="ghost" onClick={() => openEditor(a)}>Edit</Button> : null}
        {a.status === 'DRAFT' && can('announcements.schedule') ? <Button size="sm" variant="secondary" onClick={() => { setScheduleAt(toLocal(a.starts_at)); setAction({ a, kind: 'schedule' }); }}>Schedule</Button> : null}
        {(a.status === 'DRAFT' || a.status === 'SCHEDULED') && can('announcements.publish') ? <Button size="sm" onClick={() => setAction({ a, kind: 'publish' })}>Publish</Button> : null}
        {(a.status === 'SCHEDULED' || a.status === 'PUBLISHED') && can('announcements.publish') ? <Button size="sm" variant="secondary" onClick={() => setAction({ a, kind: 'unpublish' })}>Take down</Button> : null}
      </div>) },
  ];

  if (!can('announcements.read')) return (<><PageHeader title="Announcements" /><Card><NotAvailable reason="Your role does not include announcements." /></Card></>);
  return (
    <>
      <PageHeader title="Announcements" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Announcements' }]}
        description="In-app banners, plain text. Learners see published announcements only while the learner_announcements flag is on. No push or email notification is ever sent."
        actions={can('announcements.draft') ? <Button icon={<Plus className="h-4 w-4" aria-hidden />} onClick={() => openEditor('new')}>New draft</Button> : null} />
      <Tabs label="Announcement status" value={status} onChange={setStatus}
        tabs={(['DRAFT', 'SCHEDULED', 'PUBLISHED', 'ARCHIVED'] as Status[]).map((k) => ({ key: k, label: titleCase(k) }))} />
      <Card padded={false}>
        {list.loading && !list.data ? <div className="p-5"><LoadingRows /></div> : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
          : list.data?.announcements.length ? <DataTable caption="Announcements" columns={cols} rows={list.data.announcements} rowKey={(a) => a.id} />
          : <EmptyState title={`No ${status.toLowerCase()} announcements`} />}
      </Card>

      <Dialog open={!!editing} onClose={() => setEditing(null)} wide title={editing === 'new' ? 'New announcement draft' : 'Edit draft'}
        footer={<><Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
          <Button onClick={saveDraft} loading={busy} disabled={draft.title.trim().length < 3 || draft.body.trim().length < 3}>Save draft</Button></>}>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="grid gap-3">
            <Field label="Title" htmlFor="ann-title" hint="3–80 characters"><Input id="ann-title" value={draft.title} maxLength={80} onChange={(e) => setDraft({ ...draft, title: e.target.value })} /></Field>
            <Field label="Body" htmlFor="ann-body" hint="3–500 characters, plain text"><Textarea id="ann-body" value={draft.body} maxLength={500} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></Field>
            <Field label="Audience" htmlFor="ann-aud"><Select id="ann-aud" value={draft.audience} onChange={(e) => setDraft({ ...draft, audience: e.target.value as Draft['audience'] })}>
              <option value="all">Everyone</option><option value="free">Free accounts</option><option value="pro">Pro accounts</option></Select></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Starts, UTC (optional)" htmlFor="ann-start"><Input id="ann-start" type="datetime-local" value={draft.starts_at} onChange={(e) => setDraft({ ...draft, starts_at: e.target.value })} /></Field>
              <Field label="Ends, UTC (optional)" htmlFor="ann-end"><Input id="ann-end" type="datetime-local" value={draft.ends_at} onChange={(e) => setDraft({ ...draft, ends_at: e.target.value })} /></Field>
            </div>
          </div>
          <Preview a={draft} />
        </div>
      </Dialog>

      <ReasonDialog open={!!action} onClose={() => setAction(null)} busy={busy}
        confirmLabel={action?.kind === 'publish' ? 'Publish' : action?.kind === 'schedule' ? 'Schedule' : 'Take down'} danger={action?.kind === 'unpublish'}
        title={action?.kind === 'publish' ? 'Publish this announcement?' : action?.kind === 'schedule' ? 'Schedule this announcement?' : 'Take this announcement down?'}
        description={action?.kind === 'publish' ? 'It becomes visible in the app while learner_announcements is on. No notification is sent.' : undefined}
        onConfirm={(reason) => action ? run(() => adminSend('POST', `announcements/${action.a.id}/${action.kind}`,
          { reason, expected_version: action.a.version, ...(action.kind === 'schedule' ? { starts_at: toIso(scheduleAt) } : {}) }),
          action.kind === 'publish' ? 'Published' : action.kind === 'schedule' ? 'Scheduled' : 'Taken down') : undefined}>
        {action ? <Preview a={action.a} /> : null}
        {action?.kind === 'schedule' ? <Field label="Starts at (UTC)" htmlFor="ann-sched"><Input id="ann-sched" type="datetime-local" value={scheduleAt} onChange={(e) => setScheduleAt(e.target.value)} /></Field> : null}
      </ReasonDialog>
    </>
  );
}
