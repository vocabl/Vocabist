'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useState } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Card, Field, Input, Select, Textarea } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { Dialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { Async, Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { CaseNote, SupportCase } from '@/types/admin2';

type Status = 'open' | 'escalated' | 'resolved';
const CATEGORIES = ['account', 'sign_in', 'billing', 'learning', 'content', 'technical', 'other'];

function CaseView({ id, onChanged }: { id: string; onChanged: () => void }) {
  const toast = useToast();
  const c = useApi(`case:${id}`, (s) => adminGet<{ case: SupportCase; notes: CaseNote[] }>(`support/cases/${id}`, undefined, s));
  const [note, setNote] = useState('');
  const [resolution, setResolution] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast.show(ok, 'success'); c.reload(); onChanged(); }
    catch (e) { toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error'); }
    finally { setBusy(false); }
  };
  return (
    <Async state={c}>
      {({ case: k, notes }) => (
        <div className="space-y-5">
          <Facts items={[['Account', <Link key="u" href={`/users/${encodeURIComponent(k.user_id)}`} className="hover:underline"><code className="text-xs">{k.user_id}</code></Link>],
            ['Category', titleCase(k.category)], ['Priority', titleCase(k.priority)],
            ['Status', <Badge key="s" tone={k.status === 'resolved' ? 'success' : k.status === 'escalated' ? 'danger' : 'warning'}>{titleCase(k.status)}</Badge>],
            ['Opened', dateTime(k.created_at)], ['Resolution', k.resolution ?? '—']]} />
          <div>
            <h3 className="mb-2 text-sm font-semibold">Notes</h3>
            <Timeline entries={notes.map((n) => ({ at: n.created_at, action: n.body, actor: n.author }))} />
            <form className="mt-3 space-y-2" onSubmit={(e) => { e.preventDefault(); if (note.trim()) void run(() => adminSend('POST', `support/cases/${id}/notes`, { body: note.trim() }).then(() => setNote('')), 'Note added'); }}>
              <Field label="Add a note" htmlFor="case-note" hint="Plain text, visible to support staff. Never paste passwords, codes or payment details.">
                <Textarea id="case-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} /></Field>
              <Button type="submit" size="sm" disabled={!note.trim() || busy}>Add note</Button>
            </form>
          </div>
          <div className="flex flex-wrap items-end gap-2 border-t border-border pt-4">
            {k.status !== 'escalated' ? <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(() => adminSend('POST', `support/cases/${id}/status`, { status: 'escalated', expected_version: k.version }), 'Escalated')}>Escalate</Button> : null}
            {k.status === 'resolved' ? <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(() => adminSend('POST', `support/cases/${id}/status`, { status: 'open', expected_version: k.version }), 'Reopened')}>Reopen</Button> : (
              <>
                <div className="min-w-[240px] flex-1"><label htmlFor="resolution" className="sr-only">Resolution</label>
                  <Input id="resolution" value={resolution} onChange={(e) => setResolution(e.target.value)} placeholder="Resolution (3–500 characters)" maxLength={500} /></div>
                <Button size="sm" disabled={busy || resolution.trim().length < 3} onClick={() => run(() => adminSend('POST', `support/cases/${id}/status`, { status: 'resolved', resolution: resolution.trim(), expected_version: k.version }), 'Resolved')}>Resolve</Button>
              </>)}
          </div>
        </div>
      )}
    </Async>
  );
}

function Support() {
  const params = useSearchParams();
  const { can } = useAdmin();
  const toast = useToast();
  const [status, setStatus] = useState<Status>('open');
  const [selected, setSelected] = useState<string | null>(params.get('case'));
  const [opening, setOpening] = useState(Boolean(params.get('user')));
  const [form, setForm] = useState({ user_id: params.get('user') ?? '', subject: '', category: 'other', priority: 'normal', note: '' });
  const [busy, setBusy] = useState(false);
  const list = useApi(can('support.cases') ? `cases:${status}` : null, (s) => adminGet<{ cases: SupportCase[] }>('support/cases', { status }, s));

  const open = async () => {
    setBusy(true);
    try {
      const r = await adminSend<{ case: SupportCase }>('POST', 'support/cases', { ...form, note: form.note.trim() || undefined });
      toast.show('Case opened', 'success');
      setOpening(false);
      setSelected(r.case.id);
      setStatus('open');
      list.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The case could not be opened.', 'error');
    } finally { setBusy(false); }
  };

  const cols: Column<SupportCase>[] = [
    { key: 's', header: 'Subject', cell: (c) => <span className="font-medium text-ink">{c.subject}</span> },
    { key: 'u', header: 'Account', hideOnMobile: true, cell: (c) => <code className="text-xs">{c.user_id}</code> },
    { key: 'c', header: 'Category', cell: (c) => titleCase(c.category) },
    { key: 'p', header: 'Priority', hideOnMobile: true, cell: (c) => <Badge tone={c.priority === 'high' ? 'danger' : 'neutral'}>{titleCase(c.priority)}</Badge> },
    { key: 'up', header: 'Updated', hideOnMobile: true, cell: (c) => dateTime(c.updated_at) },
  ];

  if (!can('support.cases')) return (<><PageHeader title="Support" /><Card><NotAvailable reason="Your role does not include support cases." /></Card></>);
  return (
    <>
      <PageHeader title="Support" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Support' }]}
        description="Support cases with notes, escalation and resolution. Every change is audited. Raman conversations are never available here."
        actions={<Button icon={<Plus className="h-4 w-4" aria-hidden />} onClick={() => setOpening(true)}>Open a case</Button>} />
      <Tabs label="Case status" value={status} onChange={(s) => setStatus(s)} tabs={[{ key: 'open', label: 'Open' }, { key: 'escalated', label: 'Escalated' }, { key: 'resolved', label: 'Resolved' }]} />
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3" padded={false}>
          {list.loading && !list.data ? <div className="p-5"><LoadingRows /></div> : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
            : list.data?.cases.length ? <DataTable caption="Support cases" columns={cols} rows={list.data.cases} rowKey={(c) => c.id} onRowClick={(c) => setSelected(c.id)} />
            : <EmptyState title={`No ${status} cases`} />}
        </Card>
        <Card title="Case" className="lg:col-span-2">
          {selected ? <CaseView id={selected} onChanged={list.reload} /> : <EmptyState title="Select a case" />}
        </Card>
      </div>
      <Dialog open={opening} onClose={() => setOpening(false)} title="Open a support case" wide
        footer={<><Button variant="secondary" onClick={() => setOpening(false)}>Cancel</Button>
          <Button onClick={open} loading={busy} disabled={!form.user_id.startsWith('user_') || form.subject.trim().length < 3}>Open case</Button></>}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="User ID" htmlFor="case-user"><Input id="case-user" value={form.user_id} onChange={(e) => setForm({ ...form, user_id: e.target.value.trim() })} placeholder="user_…" /></Field>
          <Field label="Subject" htmlFor="case-subject"><Input id="case-subject" value={form.subject} maxLength={120} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></Field>
          <Field label="Category" htmlFor="case-cat"><Select id="case-cat" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
            {CATEGORIES.map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</Select></Field>
          <Field label="Priority" htmlFor="case-pri"><Select id="case-pri" value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
            {['low', 'normal', 'high'].map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</Select></Field>
          <div className="sm:col-span-2"><Field label="First note (optional)" htmlFor="case-first" hint="Plain text. No passwords, codes or payment details.">
            <Textarea id="case-first" value={form.note} maxLength={2000} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field></div>
        </div>
      </Dialog>
    </>
  );
}

export default function SupportPage() {
  return <Suspense fallback={null}><Support /></Suspense>;
}
