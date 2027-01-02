'use client';

import { useState } from 'react';
import { CheckCircle2, ShieldAlert } from 'lucide-react';
import { Badge, Button, Card, Field, Select } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, Pagination, SearchBox, Tabs, type Column } from '@/components/ui/data';
import { Dialog } from '@/components/ui/Dialog';
import { NotAvailable } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { Async, ReasonDialog, Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateOnly, num, titleCase } from '@/lib/client/format';
import type { ExamReviewDetail, ExamReviewItem, ExamReviewList } from '@/types/admin2';

type SyllabusStatus = { dataset_id?: string; source: string; exams_registered: number; exams_with_topics: number; exams_not_generated: number; topics_total: number; topics_pending_review: number; topics_research: number; topics_approved: number; note: string; generation_jobs: { available: boolean; reason: string }; exams: { exam_slug: string; state: string; topics: number }[] };

type Source = { source_id: string; exam_slug: string; title?: string; publisher?: string; url?: string; source_url?: string;
  license_status?: string; retrieved_at?: string; freshness: { needs_reverification?: boolean; flags?: string[] } };
type Coverage = { exam_slug: string; [k: string]: unknown };

const STATUSES = ['research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived'];
const BLOCKER_TEXT: Record<string, string> = {
  rights_do_not_permit_approval: 'The licence does not permit approval',
  source_type_cannot_be_approved_as_verified: 'AI practice or an unverified lead cannot be approved',
  source_not_in_registry: 'Its source is not in the server registry',
  missing_source_provenance: 'No source recorded',
  invalid_official_pyq_claim: 'Claims to be an official paper question without an official paper',
  official_claim_not_backed_by_source: 'Claims an official source the registry does not confirm',
  source_not_on_official_domain: 'Its source is not on the issuing authority’s domain',
  missing_canonical_word_id: 'No canonical word id',
  invalid_source_type: 'Unknown source type',
};
const PAGE = 25;

function statusTone(s: string): 'success' | 'warning' | 'danger' | 'neutral' {
  return s === 'approved' ? 'success' : s === 'needs_correction' ? 'warning' : s === 'rejected' ? 'danger' : 'neutral';
}

function ReviewPanel({ fingerprint, onClose, onChanged }: { fingerprint: string; onClose: () => void; onChanged: () => void }) {
  const { can } = useAdmin();
  const toast = useToast();
  const detail = useApi(`exd:${fingerprint}`, (s) => adminGet<ExamReviewDetail>(`exams/review/items/${fingerprint}`, undefined, s));
  const [to, setTo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const decide = async (reason: string) => {
    if (!to || !detail.data) return;
    setBusy(true);
    try {
      await adminSend('POST', `exams/review/items/${fingerprint}/decision`, { to_status: to, reason, expected_version: detail.data.item.version });
      toast.show(`Saved: ${titleCase(to)}.`, 'success');
      setTo(null);
      detail.reload();
      onChanged();
    } catch (e) {
      const blockers = e instanceof ApiError ? ((e.detail as { detail?: { blockers?: string[] } } | null)?.detail?.blockers ?? []) : [];
      toast.show(blockers.length ? `Refused: ${blockers.map((b) => BLOCKER_TEXT[b] ?? b).join('; ')}.`
        : e instanceof ApiError ? e.message : 'The decision was not saved.', 'error');
      if (e instanceof ApiError && e.status === 409) { setTo(null); detail.reload(); }
    } finally { setBusy(false); }
  };

  return (
    <Dialog open onClose={onClose} wide title="Exam item review" description="Content, source and licence come from the server's dataset. Decisions are recorded with your reason.">
      <Async state={detail}>{(d) => (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(d.item.status)}>{titleCase(d.item.status)}</Badge>
            {d.item.stale ? <Badge tone="warning">Changed since the last decision</Badge> : null}
            <code className="text-xs text-muted">{d.item.fingerprint}</code>
          </div>
          <Facts items={Object.entries(d.content).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object')
            .map(([k, v]) => [titleCase(k), String(v)] as [string, string])
            .concat(Array.isArray(d.content.options) ? [['Options', (d.content.options as unknown[]).map(String).join(' · ')]] : [])
            .concat(d.answer_index !== null && d.answer_index !== undefined ? [['Answer', String(d.answer_index)]] : [])} />
          <section aria-label="Source">
            <h3 className="mb-2 text-sm font-semibold">Source</h3>
            {d.source ? (
              <div className="space-y-1 text-sm">
                <p>{d.source.source_url ? <a className="text-brand hover:underline" href={d.source.source_url} target="_blank" rel="noreferrer noopener">{d.source.title ?? d.source.source_id}</a> : d.source.title ?? d.source.source_id}</p>
                <p className="text-xs text-muted">{titleCase(d.source.source_type)} · licence {titleCase(d.source.license_status)} · retrieved {dateOnly(d.source.retrieved_at)}
                  {d.source.validation.is_official_domain ? ' · official domain' : ''}</p>
                {d.source.validation.issues.length ? <p className="text-xs text-danger">Source issues: {d.source.validation.issues.join(', ')}</p> : null}
                {d.source.freshness.needs_reverification ? <p className="text-xs text-warning">Re-verify: {d.source.freshness.flags.join(', ')}</p> : null}
              </div>) : <p className="text-sm text-danger">This source is not in the server registry.</p>}
          </section>
          {d.item.approval_blockers.length ? (
            <div className="rounded-lg bg-warning-soft px-3 py-2 text-sm text-on-warning-soft" role="note">
              <p className="flex items-center gap-2 font-medium"><ShieldAlert className="h-4 w-4" aria-hidden />Cannot be approved</p>
              <ul className="mt-1 list-disc pl-5">{d.item.approval_blockers.map((b) => <li key={b}>{BLOCKER_TEXT[b] ?? b}</li>)}</ul>
            </div>) : null}
          {!d.persisted ? <NotAvailable reason="Review decisions need migration 047, which is not available. Nothing can be recorded." />
            : can('exams.review') ? (
              <div className="flex flex-wrap gap-2">
                {d.allowed_transitions.map((t) => (
                  <Button key={t} size="sm" variant={t === 'approved' ? 'primary' : 'secondary'}
                    disabled={t === 'approved' && d.item.approval_blockers.length > 0}
                    icon={t === 'approved' ? <CheckCircle2 className="h-4 w-4" aria-hidden /> : undefined}
                    onClick={() => setTo(t)}>{t === 'approved' ? 'Approve' : `Mark ${titleCase(t).toLowerCase()}`}</Button>))}
              </div>) : <p className="text-xs text-muted">Your role can read exam content but not decide reviews.</p>}
          <p className="text-xs text-muted">{d.learner_visibility}</p>
          <section aria-label="Review history">
            <h3 className="mb-2 text-sm font-semibold">History</h3>
            <Timeline entries={d.events.map((e) => ({ at: e.decided_at, action: `${titleCase(e.from_status)} → ${titleCase(e.to_status)}`,
              actor: e.reviewer_id, reason: e.reason }))} />
          </section>
        </div>)}
      </Async>
      <ReasonDialog open={!!to} onClose={() => setTo(null)} onConfirm={decide} busy={busy} danger={to === 'rejected'}
        confirmLabel={to === 'approved' ? 'Approve' : 'Save decision'} title={`${titleCase(to ?? '')}?`}
        description={to === 'approved' ? 'The server checks the item’s own source and licence again before saving.' : 'Recorded with your reason.'} />
    </Dialog>
  );
}

export default function ExamsPage() {
  const { can } = useAdmin();
  const [tab, setTab] = useState<'review' | 'sources' | 'coverage'>('review');
  const [exam, setExam] = useState('');
  const [status, setStatus] = useState('');
  const [q, setQ] = useState('');
  const dq = useDebounced(q, 300);
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const query = { exam_slug: exam || undefined, status: status || undefined, q: dq.trim() || undefined, offset, limit: PAGE };
  const list = useApi(tab === 'review' ? `exr:${JSON.stringify(query)}` : null, (s) => adminGet<ExamReviewList>('exams/review/items', query, s));
  const sources = useApi(tab === 'sources' ? 'exs' : null, (s) => adminGet<{ sources: Source[] }>('exams/sources', undefined, s));
  const syllabus = useApi('syllabus-status', (sig) => adminGet<SyllabusStatus>('exams/syllabus/status', undefined, sig));
  const coverage = useApi(tab === 'coverage' ? 'exc' : null, (s) => adminGet<{ exams: Coverage[] }>('exams/coverage', undefined, s));

  const cols: Column<ExamReviewItem>[] = [
    { key: 'e', header: 'Exam', hideOnMobile: true, cell: (i) => (i.exam_slug ?? '').toUpperCase() },
    { key: 'k', header: 'Item', cell: (i) => (<div className="min-w-0 max-w-md"><p className="line-clamp-3 break-words font-medium text-ink">{i.label}</p>
      <p className="text-xs text-muted"><span className="md:hidden">{(i.exam_slug ?? '').toUpperCase()} · </span>{titleCase(i.record_kind)} · {i.section}</p></div>) },
    { key: 's', header: 'Status', cell: (i) => (<div className="flex flex-wrap gap-1"><Badge tone={statusTone(i.status)}>{titleCase(i.status)}</Badge>
      {i.stale ? <Badge tone="warning">Changed</Badge> : null}</div>) },
    { key: 'l', header: 'Source and licence', hideOnMobile: true, cell: (i) => <span className="text-xs">{titleCase(i.source_type)} · {titleCase(i.license_status)}</span> },
    { key: 'a', header: '', cell: (i) => <Button size="sm" variant="secondary" onClick={() => setOpen(i.fingerprint)}>Review</Button> },
  ];
  const scols: Column<Source>[] = [
    { key: 'e', header: 'Exam', cell: (s) => s.exam_slug.toUpperCase() },
    { key: 't', header: 'Source', cell: (s) => { const u = s.url ?? s.source_url; return u ? <a className="text-brand hover:underline" href={u} target="_blank" rel="noreferrer noopener">{s.title ?? s.source_id}</a> : (s.title ?? s.source_id); } },
    { key: 'l', header: 'Licence', hideOnMobile: true, cell: (s) => titleCase(s.license_status) },
    { key: 'r', header: 'Retrieved', hideOnMobile: true, cell: (s) => dateOnly(s.retrieved_at) },
    { key: 'f', header: 'Freshness', cell: (s) => s.freshness.needs_reverification ? <Badge tone="warning">Re-verify</Badge> : <Badge tone="success">Current</Badge> },
  ];

  if (!can('content.read')) return (<><PageHeader title="Exams" /><Card><NotAvailable reason="Your role does not include content." /></Card></>);
  return (
    <>
      <PageHeader title="Exam content" crumbs={[{ label: 'Content' }, { label: 'Exams' }]}
        description="Review the versioned exam dataset. The server checks each item's own source and licence; approvals are recorded with a reason and bound to the item's exact content. Learner-facing exam content does not change from here." />
            <Card title="Syllabus generation status" className="mb-4">
        <Async state={syllabus}>{(d) => (
          <div className="space-y-2 text-sm">
            <p>{d.exams_registered} exams in the versioned dataset. {d.exams_with_topics} have syllabus topics. {d.exams_not_generated} have none.</p>
            <p>{d.topics_total} topics: {d.topics_pending_review} pending review, {d.topics_research} research, {d.topics_approved} approved in the dataset.</p>
            <p className="text-xs text-muted">{d.source}. {d.generation_jobs.reason} {d.note}</p>
            <ul className="grid gap-1 sm:grid-cols-2">{d.exams.map((e) => (
              <li key={e.exam_slug} className="text-xs">{e.exam_slug}: {e.topics} topics ({e.state.replaceAll('_', ' ')})</li>
            ))}</ul>
          </div>
        )}</Async>
      </Card>
<Tabs label="Exam sections" value={tab} onChange={setTab} tabs={[{ key: 'review', label: 'Review' }, { key: 'sources', label: 'Sources' }, { key: 'coverage', label: 'Coverage' }]} />
      {tab === 'review' ? (
        <Card padded={false}>
          <div className="flex flex-wrap items-end gap-3 px-5 pt-4">
            <div className="w-full sm:w-64"><SearchBox value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Search items" label="Search exam items" /></div>
            <Field label="Exam" htmlFor="exam-filter">
              <Select id="exam-filter" value={exam} onChange={(e) => { setExam(e.target.value); setOffset(0); }} className="w-40">
                <option value="">All exams</option>
                {(list.data?.exams ?? []).map((x) => <option key={x} value={x}>{x.toUpperCase()}</option>)}
              </Select></Field>
            <Field label="Status" htmlFor="status-filter">
              <Select id="status-filter" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} className="w-44">
                <option value="">Any status</option>
                {STATUSES.map((x) => <option key={x} value={x}>{titleCase(x)}</option>)}
              </Select></Field>
          </div>
          <Async state={list} empty={(d) => !d.items.length}>{(d) => (<>
            <p className="px-5 pt-3 text-xs text-muted">{Object.entries(d.status_counts).map(([k, v]) => `${titleCase(k)}: ${num(v)}`).join(' · ')}
              {d.persisted ? '' : ' · decisions unavailable (migration 047)'}</p>
            <DataTable caption="Exam review items" columns={cols} rows={d.items} rowKey={(i) => i.fingerprint} />
            <Pagination offset={d.offset} limit={d.limit} total={d.total} onChange={setOffset} />
            <p className="px-5 pb-4 text-xs text-muted">{d.note}</p></>)}
          </Async>
        </Card>
      ) : (
        <Card padded={false}>
          {tab === 'sources' ? <Async state={sources}>{(d) => <DataTable caption="Exam sources" columns={scols} rows={d.sources} rowKey={(s) => s.source_id} />}</Async>
            : <Async state={coverage}>{(d) => (
              <ul className="divide-y divide-border">{d.exams.map((e) => (
                <li key={e.exam_slug} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
                  <span className="font-medium">{e.exam_slug.toUpperCase()}</span>
                  <span className="text-xs text-muted">{Object.entries(e).filter(([k, v]) => k !== 'exam_slug' && typeof v !== 'object').slice(0, 6).map(([k, v]) => `${titleCase(k)}: ${String(v)}`).join(' · ')}</span>
                </li>))}</ul>)}</Async>}
        </Card>
      )}
      {open ? <ReviewPanel fingerprint={open} onClose={() => setOpen(null)} onChanged={list.reload} /> : null}
    </>
  );
}
