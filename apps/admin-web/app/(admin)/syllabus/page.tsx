'use client';

import { useState } from 'react';
import { CheckCircle2, ShieldAlert } from 'lucide-react';
import { Badge, Button, Card, Checkbox, Field, Select } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, Pagination, SearchBox, StatCard, Tabs, type Column } from '@/components/ui/data';
import { Dialog } from '@/components/ui/Dialog';
import { NotAvailable } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { Async, ReasonDialog, Timeline } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { num, titleCase } from '@/lib/client/format';
import type {
  SyllabusBulkResult, SyllabusDashboard, SyllabusExamDetail, SyllabusExamList, SyllabusExamRow, SyllabusGaps,
  SyllabusMetric, SyllabusStorage, SyllabusTopicDetail, SyllabusTopicList, SyllabusTopicRow,
} from '@/types/admin2';

const PAGE = 25;
const SOURCE_LABEL: Record<string, string> = {
  global_exam_syllabus_v1: 'Global exam syllabus library',
  indian_exam_content_v1: 'Indian exam dataset',
};
const BLOCKER_TEXT: Record<string, string> = {
  ai_generated_draft_cannot_be_approved_as_verified: 'An AI-generated draft can never be approved as verified',
  invalid_provenance_class: 'Its provenance label is not one the library accepts',
  exam_not_registered: 'Its exam is not registered in the library',
  missing_source_provenance: 'No source is recorded for it',
  source_not_in_registry: 'A source it cites is not in the library registry',
  official_claim_not_backed_by_a_verified_source: 'It claims an official document, but the source was never verified',
  source_not_on_official_domain: 'Its source is not on the issuing authority’s own domain',
  vocabulary_set_not_in_library: 'It points at a vocabulary set that does not exist',
  vocabulary_set_is_an_ai_generated_draft: 'Its vocabulary set is an AI-generated draft',
  incomplete_topic_record: 'The topic record has no title or no description',
};
const STATE_TEXT: Record<string, string> = {
  with_syllabus: 'Syllabus recorded',
  incomplete_syllabus: 'Syllabus incomplete',
  without_syllabus: 'No syllabus',
};
const METRIC_ORDER = ['exams_registered', 'exams_with_syllabus', 'exams_with_incomplete_syllabus',
  'exams_without_syllabus', 'topics_total', 'topics_pending_review', 'topics_approved', 'topics_rejected',
  'topics_research', 'vocabulary_sets_total', 'approved_records_total'];

function statusTone(s: string): 'success' | 'warning' | 'danger' | 'neutral' {
  return s === 'approved' ? 'success' : s === 'needs_correction' ? 'warning' : s === 'rejected' ? 'danger' : 'neutral';
}

function blockerText(code: string): string {
  return BLOCKER_TEXT[code] ?? code.replaceAll('_', ' ');
}

function sourceBreakdown(m: SyllabusMetric): string {
  return Object.entries(m.by_source)
    .map(([k, v]) => `${SOURCE_LABEL[k] ?? k}: ${v === null ? 'not reported' : num(v)}`)
    .join(' · ');
}

/** A store that cannot record anything, or can only record in memory: said in full, never as a silent success. */
function StorageNotice({ storage }: { storage: SyllabusStorage }) {
  if (!storage.available) return <NotAvailable reason={storage.reason} />;
  if (storage.durable) return null;
  return (
    <p className="rounded-lg bg-warning-soft px-3 py-2 text-xs text-on-warning-soft" role="note">
      Decisions are not durable. {storage.reason}
    </p>
  );
}

function ExamPanel({ examId, onClose }: { examId: string; onClose: () => void }) {
  const detail = useApi(`sy-exam:${examId}`, (s) => adminGet<SyllabusExamDetail>(`syllabus/exams/${examId}`, undefined, s));
  return (
    <Dialog open onClose={onClose} wide title="Exam syllabus"
      description="Sections, topics and vocabulary sets as the versioned dataset records them. No live database is queried.">
      <Async state={detail}>{(d) => (
        <div className="space-y-5">
          <Facts items={[
            ['Exam', String(d.exam.official_name ?? examId)],
            ['Authority', String(d.exam.exam_authority ?? '—')],
            ['Category', titleCase(String(d.exam.exam_category ?? ''))],
            ['Country or region', titleCase(String(d.exam.country_region ?? ''))],
            ['Syllabus', STATE_TEXT[d.summary?.syllabus_state ?? ''] ?? '—'],
            ['Source', d.summary?.source_verified ? `Verified (HTTP ${d.summary.source_http_status})` : 'Not verified'],
            ['Topics', num(d.topics.length)],
            ['Linked lemmas', num(d.linked_lemmas.length)],
          ]} />
          <section aria-label="Sections">
            <h3 className="mb-2 text-sm font-semibold">Published sections</h3>
            {d.sections.length ? (
              <ul className="grid gap-1 sm:grid-cols-2">{d.sections.map((s) => (
                <li key={s.section_id} className="text-sm">{s.name}
                  <span className="text-xs text-muted"> · {s.duration_text ?? 'no published duration'}</span></li>))}
              </ul>) : <NotAvailable reason="The dataset records no section structure for this exam." />}
          </section>
          <section aria-label="Topics">
            <h3 className="mb-2 text-sm font-semibold">Topics</h3>
            {d.topic_hierarchy.length ? (
              <ul className="space-y-1">{d.topic_hierarchy.map((t) => (
                <li key={t.topic_id} className="text-sm" style={{ paddingLeft: `${t.depth * 16}px` }}>
                  {t.title} <Badge tone={statusTone(t.status)}>{titleCase(t.status)}</Badge></li>))}
              </ul>) : <NotAvailable reason="No topic exists for this exam in the dataset. Nothing generated it: no syllabus generation pipeline exists." />}
          </section>
          <section aria-label="Vocabulary sets">
            <h3 className="mb-2 text-sm font-semibold">Vocabulary sets</h3>
            {d.vocabulary_sets.length ? (
              <ul className="space-y-1">{d.vocabulary_sets.map((v) => (
                <li key={v.set_id} className="text-sm">{v.title}
                  <span className="text-xs text-muted"> · {v.cefr_level ?? 'no CEFR level'} · {num(v.words)} words · {titleCase(v.review_status)}</span></li>))}
              </ul>) : <NotAvailable reason="No topic of this exam points at a vocabulary set." />}
          </section>
          <p className="text-xs text-muted">{d.note}</p>
        </div>)}
      </Async>
    </Dialog>
  );
}

function TopicPanel({ topicId, onClose, onChanged }: { topicId: string; onClose: () => void; onChanged: () => void }) {
  const { can } = useAdmin();
  const toast = useToast();
  const detail = useApi(`sy-topic:${topicId}`, (s) => adminGet<SyllabusTopicDetail>(`syllabus/topics/${topicId}`, undefined, s));
  const [to, setTo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const decide = async (reason: string) => {
    if (!to || !detail.data) return;
    setBusy(true);
    try {
      const r = await adminSend<{ persisted: boolean }>('POST', `syllabus/topics/${topicId}/review`,
        { to_status: to, reason, expected_version: detail.data.topic.version });
      toast.show(r.persisted ? `Saved: ${titleCase(to)}.` : `Recorded: ${titleCase(to)}. The decision is not durable.`, 'success');
      setTo(null);
      detail.reload();
      onChanged();
    } catch (e) {
      const blockers = e instanceof ApiError ? ((e.detail as { detail?: { blockers?: string[] } } | null)?.detail?.blockers ?? []) : [];
      toast.show(blockers.length ? `Refused: ${blockers.map(blockerText).join('; ')}.`
        : e instanceof ApiError ? e.message : 'The decision was not saved.', 'error');
      if (e instanceof ApiError && e.status === 409) { setTo(null); detail.reload(); }
    } finally { setBusy(false); }
  };

  return (
    <Dialog open onClose={onClose} wide title="Syllabus topic review"
      description="The topic, its provenance and its sources come from the server's dataset. Decisions are recorded with your reason.">
      <Async state={detail}>{(d) => (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(d.topic.status)}>{titleCase(d.topic.status)}</Badge>
            {d.topic.stale ? <Badge tone="warning">Changed since the last decision</Badge> : null}
            <code className="text-xs text-muted">{d.topic.topic_id}</code>
          </div>
          <Facts items={[
            ['Exam', d.topic.exam_name ?? d.topic.exam_id ?? '—'],
            ['Section', d.topic.section ?? '—'],
            ['Skill', titleCase(d.topic.skill ?? '')],
            ['Provenance', titleCase(d.topic.provenance_class ?? '')],
            ['Dataset status', titleCase(d.topic.dataset_status ?? '')],
            ['Depth', num(d.topic.depth)],
            ['Title', d.topic.title ?? '—'],
            ['Description', String(d.content.description ?? '—')],
          ]} />
          <section aria-label="Sources">
            <h3 className="mb-2 text-sm font-semibold">Sources</h3>
            {d.sources.length ? (
              <ul className="space-y-1 text-sm">{d.sources.map((s) => (
                <li key={s.source_id}>{s.source_url
                  ? <a className="text-brand hover:underline" href={s.source_url} target="_blank" rel="noreferrer noopener">{s.source_id}</a>
                  : s.source_id}
                  <span className="text-xs text-muted"> · HTTP {s.http_status ?? 'not recorded'} · verified {s.verified_on ?? 'never'}</span></li>))}
              </ul>) : <NotAvailable reason="This topic cites no source in the library registry." />}
          </section>
          <section aria-label="Vocabulary">
            <h3 className="mb-2 text-sm font-semibold">Vocabulary sets</h3>
            {d.vocabulary_sets.length ? (
              <ul className="space-y-1 text-sm">{d.vocabulary_sets.map((v) => (
                <li key={v.set_id}>{v.title}<span className="text-xs text-muted"> · {num(v.words)} words · {titleCase(v.review_status)}</span></li>))}
              </ul>) : <NotAvailable reason="No vocabulary set is attached to this topic." />}
          </section>
          {d.topic.approval_blockers.length ? (
            <div className="rounded-lg bg-warning-soft px-3 py-2 text-sm text-on-warning-soft" role="note">
              <p className="flex items-center gap-2 font-medium"><ShieldAlert className="h-4 w-4" aria-hidden />Cannot be approved</p>
              <ul className="mt-1 list-disc pl-5">{d.topic.approval_blockers.map((b) => <li key={b}>{blockerText(b)}</li>)}</ul>
            </div>) : null}
          <StorageNotice storage={d.review_storage} />
          {d.review_storage.available ? (
            can('exams.review') ? (
              <div className="flex flex-wrap gap-2">
                {d.allowed_transitions.map((t) => (
                  <Button key={t} size="sm" variant={t === 'approved' ? 'primary' : 'secondary'}
                    disabled={t === 'approved' && d.topic.approval_blockers.length > 0}
                    icon={t === 'approved' ? <CheckCircle2 className="h-4 w-4" aria-hidden /> : undefined}
                    onClick={() => setTo(t)}>{t === 'approved' ? 'Approve' : `Mark ${titleCase(t).toLowerCase()}`}</Button>))}
              </div>
            ) : <p className="text-xs text-muted">Your role can read syllabus content but not decide reviews.</p>
          ) : null}
          <p className="text-xs text-muted">{d.note}</p>
          <section aria-label="Review history">
            <h3 className="mb-2 text-sm font-semibold">History</h3>
            <Timeline entries={d.events.map((e) => ({ at: e.decided_at, action: `${titleCase(e.from_status)} → ${titleCase(e.to_status)}`,
              actor: e.reviewer_id, reason: e.reason }))} />
          </section>
        </div>)}
      </Async>
      <ReasonDialog open={!!to} onClose={() => setTo(null)} onConfirm={decide} busy={busy} danger={to === 'rejected'}
        confirmLabel={to === 'approved' ? 'Approve' : 'Save decision'} title={`${titleCase(to ?? '')}?`}
        description={to === 'approved' ? 'The server checks this topic’s own provenance and sources again before saving.' : 'Recorded with your reason.'} />
    </Dialog>
  );
}

export default function SyllabusPage() {
  const { can } = useAdmin();
  const toast = useToast();
  const [tab, setTab] = useState<'overview' | 'exams' | 'topics' | 'gaps' | 'review'>('overview');
  const [category, setCategory] = useState('');
  const [country, setCountry] = useState('');
  const [state, setState] = useState('');
  const [examQuery, setExamQuery] = useState('');
  const dExamQuery = useDebounced(examQuery, 300);
  const [examOffset, setExamOffset] = useState(0);
  const [exam, setExam] = useState('');
  const [status, setStatus] = useState('');
  const [topicQuery, setTopicQuery] = useState('');
  const dTopicQuery = useDebounced(topicQuery, 300);
  const [topicOffset, setTopicOffset] = useState(0);
  const [openExam, setOpenExam] = useState<string | null>(null);
  const [openTopic, setOpenTopic] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [bulkTo, setBulkTo] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);

  const dashboard = useApi('sy-dashboard', (s) => adminGet<SyllabusDashboard>('syllabus/dashboard', undefined, s));
  const examQ = { category: category || undefined, country: country || undefined,
    has_syllabus: state ? state === 'with' : undefined, q: dExamQuery.trim() || undefined, offset: examOffset, limit: PAGE };
  const exams = useApi(tab === 'exams' ? `sy-exams:${JSON.stringify(examQ)}` : null,
    (s) => adminGet<SyllabusExamList>('syllabus/exams', examQ, s));
  const topicQ = { exam_id: exam || undefined, status: status || undefined, q: dTopicQuery.trim() || undefined,
    offset: topicOffset, limit: PAGE };
  const topics = useApi(tab === 'topics' ? `sy-topics:${JSON.stringify(topicQ)}` : null,
    (s) => adminGet<SyllabusTopicList>('syllabus/topics', topicQ, s));
  const queue = useApi(tab === 'review' ? `sy-queue:${exam}` : null,
    (s) => adminGet<SyllabusTopicList>('syllabus/topics', { status: 'pending_review', exam_id: exam || undefined, limit: 100 }, s));
  const gaps = useApi(tab === 'gaps' ? 'sy-gaps' : null, (s) => adminGet<SyllabusGaps>('syllabus/gaps', { limit: 100 }, s));
  // The exam filter needs every registered exam, not only those on the current page of topics.
  const examIds = useApi(tab === 'topics' || tab === 'review' ? 'sy-exam-ids' : null,
    (s) => adminGet<SyllabusExamList>('syllabus/exams', { has_syllabus: true, limit: 100 }, s));

  const reloadAll = () => { dashboard.reload(); topics.reload(); queue.reload(); };
  const selectedRows = (queue.data?.topics ?? []).filter((t) => selected.includes(t.topic_id));
  const blockedSelection = selectedRows.some((t) => t.approval_blockers.length > 0);

  const bulkReview = async (reason: string) => {
    if (!bulkTo || !selected.length) return;
    setBulkBusy(true);
    try {
      const r = await adminSend<SyllabusBulkResult>('POST', 'syllabus/review/bulk',
        { topic_ids: selected, confirm: selected.length, to_status: bulkTo, reason });
      toast.show(`${num(r.counts.succeeded)} recorded, ${num(r.counts.failed)} refused, ${num(r.counts.skipped)} skipped.`,
        r.counts.failed ? 'info' : 'success');
      setBulkTo(null);
      setSelected([]);
      reloadAll();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The bulk review was not recorded.', 'error');
    } finally { setBulkBusy(false); }
  };

  const examCols: Column<SyllabusExamRow>[] = [
    { key: 'e', header: 'Exam', cell: (r) => (<div className="min-w-0 max-w-md"><p className="font-medium text-ink">{r.official_name ?? r.exam_id}</p>
      <p className="text-xs text-muted">{r.exam_id} · {titleCase(r.exam_category ?? '')} · {titleCase(r.country_region ?? '')}</p></div>) },
    { key: 's', header: 'Syllabus', cell: (r) => (<Badge tone={r.syllabus_state === 'with_syllabus' ? 'success'
      : r.syllabus_state === 'incomplete_syllabus' ? 'warning' : 'neutral'}>{STATE_TEXT[r.syllabus_state]}</Badge>) },
    { key: 'c', header: 'Content', hideOnMobile: true, cell: (r) => (
      <span className="text-xs">{num(r.sections)} sections · {num(r.topics)} topics · {num(r.vocabulary_sets)} sets · {num(r.linked_lemmas)} lemmas</span>) },
    { key: 'v', header: 'Source', hideOnMobile: true, cell: (r) => r.source_verified
      ? <Badge tone="success">Verified</Badge> : <Badge tone="warning">Unverified</Badge> },
    { key: 'a', header: '', cell: (r) => <Button size="sm" variant="secondary" onClick={() => setOpenExam(r.exam_id)}>Open</Button> },
  ];
  const topicCols: Column<SyllabusTopicRow>[] = [
    { key: 't', header: 'Topic', cell: (r) => (<div className="min-w-0 max-w-md"><p className="font-medium text-ink">{r.title}</p>
      <p className="text-xs text-muted">{r.exam_id} · {r.section} · {titleCase(r.provenance_class ?? '')}</p></div>) },
    { key: 's', header: 'Status', cell: (r) => (<div className="flex flex-wrap gap-1"><Badge tone={statusTone(r.status)}>{titleCase(r.status)}</Badge>
      {r.stale ? <Badge tone="warning">Changed</Badge> : null}</div>) },
    { key: 'v', header: 'Vocabulary', hideOnMobile: true, cell: (r) => r.vocabulary_set_ids.length
      ? <span className="text-xs">{num(r.vocabulary_set_ids.length)} sets</span> : <Badge tone="warning">No set</Badge> },
    { key: 'a', header: '', cell: (r) => <Button size="sm" variant="secondary" onClick={() => setOpenTopic(r.topic_id)}>Review</Button> },
  ];

  if (!can('content.read')) return (<><PageHeader title="Syllabus" /><Card><NotAvailable reason="Your role does not include content." /></Card></>);
  return (
    <>
      <PageHeader title="Syllabus management" crumbs={[{ label: 'Content' }, { label: 'Syllabus' }]}
        description="Registered exams, their syllabus topics and vocabulary sets from the two versioned datasets, the gaps between them, and human review. Nothing here is generated and nothing is published to learners." />
      <Tabs label="Syllabus sections" value={tab} onChange={setTab} tabs={[{ key: 'overview', label: 'Overview' },
        { key: 'exams', label: 'Exams' }, { key: 'topics', label: 'Topics' }, { key: 'gaps', label: 'Gaps' },
        { key: 'review', label: 'Review' }]} />

      {tab === 'overview' ? (
        <Async state={dashboard}>{(d) => (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {METRIC_ORDER.filter((k) => d.metrics[k]).map((k) => {
                const m = d.metrics[k]!;
                return <StatCard key={k} label={m.label} value={m.total === null ? '—' : num(m.total)}
                  hint={<span>{sourceBreakdown(m)}{m.incomplete_reason ? <><br />{m.incomplete_reason}</> : null}</span>} />;
              })}
            </div>
            <Card title="Syllabus generation">
              <div className="space-y-2 text-sm">
                <NotAvailable reason={d.generation.reason} />
                <p className="text-xs text-muted">Generation failures: {d.generation.generation_failures.reason}</p>
                <p className="text-xs text-muted">Last generation: {d.generation.last_generation_timestamps.reason}</p>
                <p className="text-xs text-muted">{d.generation.what_exists_instead}</p>
                <ul className="list-disc pl-5 text-xs text-muted">{d.generation.checked.map((c) => <li key={c}>{c}</li>)}</ul>
              </div>
            </Card>
            <Card title="Where the numbers come from">
              <ul className="space-y-1 text-xs text-muted">
                {Object.entries(d.sources).map(([k, s]) => (
                  <li key={k}>{SOURCE_LABEL[k] ?? k}: {s.module} · dataset {s.dataset_id ?? 'unknown'} · fetched {s.dataset_retrieved_at ?? 'unknown'} · {s.source}</li>))}
              </ul>
              <p className="mt-2 text-xs text-muted">Dataset validation: {d.library_validation.ok ? 'no structural issues' : `${num(d.library_validation.issues.length)} issues`}. {d.note}</p>
            </Card>
            <Card title="Gaps">
              <ul className="grid gap-1 text-sm sm:grid-cols-2">{Object.entries(d.gaps).map(([k, v]) => (
                <li key={k}>{titleCase(k)}: <span className="tabular-nums">{num(v)}</span></li>))}</ul>
            </Card>
            <Card title="Recording review decisions"><StorageNotice storage={d.review_storage} /></Card>
          </div>)}
        </Async>
      ) : null}

      {tab === 'exams' ? (
        <Card padded={false}>
          <div className="flex flex-wrap items-end gap-3 px-5 pt-4">
            <div className="w-full sm:w-64"><SearchBox value={examQuery} onChange={(v) => { setExamQuery(v); setExamOffset(0); }}
              placeholder="Search exams" label="Search exams" /></div>
            <Field label="Category" htmlFor="sy-category">
              <Select id="sy-category" value={category} onChange={(e) => { setCategory(e.target.value); setExamOffset(0); }} className="w-56">
                <option value="">All categories</option>
                {(exams.data?.facets.categories ?? []).map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}
              </Select></Field>
            <Field label="Country or region" htmlFor="sy-country">
              <Select id="sy-country" value={country} onChange={(e) => { setCountry(e.target.value); setExamOffset(0); }} className="w-44">
                <option value="">Anywhere</option>
                {(exams.data?.facets.countries ?? []).map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}
              </Select></Field>
            <Field label="Syllabus" htmlFor="sy-state">
              <Select id="sy-state" value={state} onChange={(e) => { setState(e.target.value); setExamOffset(0); }} className="w-44">
                <option value="">Any</option>
                <option value="with">Has syllabus data</option>
                <option value="without">No syllabus</option>
              </Select></Field>
          </div>
          <Async state={exams} empty={(d) => !d.exams.length}>{(d) => (<>
            <p className="px-5 pt-3 text-xs text-muted">{Object.entries(d.state_counts).map(([k, v]) => `${STATE_TEXT[k] ?? k}: ${num(v)}`).join(' · ')}</p>
            <DataTable caption="Registered exams" columns={examCols} rows={d.exams} rowKey={(r) => r.exam_id} />
            <Pagination offset={d.offset} limit={d.limit} total={d.total} onChange={setExamOffset} />
            <p className="px-5 pb-4 text-xs text-muted">{d.note}</p></>)}
          </Async>
        </Card>
      ) : null}

      {tab === 'topics' ? (
        <Card padded={false}>
          <div className="flex flex-wrap items-end gap-3 px-5 pt-4">
            <div className="w-full sm:w-64"><SearchBox value={topicQuery} onChange={(v) => { setTopicQuery(v); setTopicOffset(0); }}
              placeholder="Search topics" label="Search syllabus topics" /></div>
            <Field label="Exam" htmlFor="sy-exam">
              <Select id="sy-exam" value={exam} onChange={(e) => { setExam(e.target.value); setTopicOffset(0); }} className="w-56">
                <option value="">All exams</option>
                {(examIds.data?.exams ?? []).map((e) => <option key={e.exam_id} value={e.exam_id}>{e.official_name ?? e.exam_id}</option>)}
              </Select></Field>
            <Field label="Status" htmlFor="sy-status">
              <Select id="sy-status" value={status} onChange={(e) => { setStatus(e.target.value); setTopicOffset(0); }} className="w-44">
                <option value="">Any status</option>
                {(dashboard.data?.review_status_vocabulary ?? []).map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
              </Select></Field>
          </div>
          <Async state={topics} empty={(d) => !d.topics.length}>{(d) => (<>
            <p className="px-5 pt-3 text-xs text-muted">{Object.entries(d.status_counts).map(([k, v]) => `${titleCase(k)}: ${num(v)}`).join(' · ')}</p>
            <DataTable caption="Syllabus topics" columns={topicCols} rows={d.topics} rowKey={(r) => r.topic_id} />
            <Pagination offset={d.offset} limit={d.limit} total={d.total} onChange={setTopicOffset} />
            <div className="px-5 pb-4"><StorageNotice storage={d.review_storage} /></div></>)}
          </Async>
        </Card>
      ) : null}

      {tab === 'gaps' ? (
        <Async state={gaps}>{(d) => (
          <div className="space-y-4">
            <Card title="Registered exams with no topic">
              {d.exams_without_topics.length ? (
                <ul className="grid gap-1 text-sm sm:grid-cols-2">{d.exams_without_topics.map((e) => (
                  <li key={e.exam_id}>{e.official_name ?? e.exam_id}<span className="text-xs text-muted"> · {num(e.sections)} published sections</span></li>))}
                </ul>) : <p className="text-sm text-muted">Every registered exam has at least one topic.</p>}
            </Card>
            <Card title="Topics with no vocabulary set">
              {d.topics_without_vocabulary_set.length ? (
                <ul className="space-y-1 text-sm">{d.topics_without_vocabulary_set.map((t) => (
                  <li key={t.topic_id}>{t.title}<span className="text-xs text-muted"> · {t.exam_id} · {t.section}</span></li>))}
                </ul>) : <p className="text-sm text-muted">Every topic points at a vocabulary set.</p>}
            </Card>
            <Card title="Published sections with no topic">
              {d.published_sections_without_a_topic.length ? (
                <ul className="grid gap-1 text-sm sm:grid-cols-2">{d.published_sections_without_a_topic.map((s) => (
                  <li key={`${s.exam_id}:${s.section_id}`}>{s.exam_id} · {s.name}</li>))}</ul>)
                : <p className="text-sm text-muted">Every published section has a topic.</p>}
            </Card>
            <Card title="Vocabulary sets no topic uses">
              {d.vocabulary_sets_not_linked_to_a_topic.length ? (
                <ul className="space-y-1 text-sm">{d.vocabulary_sets_not_linked_to_a_topic.map((v) => (
                  <li key={v.set_id}>{v.title}<span className="text-xs text-muted"> · {num(v.words)} words</span></li>))}</ul>)
                : <p className="text-sm text-muted">Every vocabulary set is used by a topic.</p>}
            </Card>
            <p className="text-xs text-muted">{d.note} At most {num(d.limit)} rows per list.</p>
          </div>)}
        </Async>
      ) : null}

      {tab === 'review' ? (
        <Card padded={false} title="Topics pending review">
          <Async state={queue} empty={(d) => !d.topics.length}>{(d) => (<>
            <div className="space-y-2 px-5 pt-4">
              <StorageNotice storage={d.review_storage} />
              {!can('exams.review') ? <p className="text-xs text-muted">Your role can read syllabus content but not decide reviews.</p> : null}
            </div>
            <ul className="divide-y divide-border">{d.topics.map((t) => (
              <li key={t.topic_id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
                <Checkbox id={`sel-${t.topic_id}`} checked={selected.includes(t.topic_id)}
                  onChange={(v) => setSelected((cur) => v ? [...cur, t.topic_id] : cur.filter((x) => x !== t.topic_id))}
                  label={<span className="text-sm">{t.title}
                    <span className="text-xs text-muted"> · {t.exam_id} · {titleCase(t.provenance_class ?? '')}</span>
                    {t.approval_blockers.length ? <span className="ml-2 text-xs text-warning">Cannot be approved: {t.approval_blockers.map(blockerText).join('; ')}</span> : null}
                  </span>} />
                <Button size="sm" variant="secondary" onClick={() => setOpenTopic(t.topic_id)}>Open</Button>
              </li>))}
            </ul>
            <div className="flex flex-wrap items-center gap-2 border-t border-border px-5 py-3">
              <p className="text-xs text-muted">{num(selected.length)} selected of {num(d.total)} pending. At most 100 per bulk decision.</p>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="primary" icon={<CheckCircle2 className="h-4 w-4" aria-hidden />}
                  disabled={!can('exams.review') || !d.review_storage.available || !selected.length || selected.length > 100 || blockedSelection}
                  onClick={() => setBulkTo('approved')}>Approve selected</Button>
                <Button size="sm" variant="secondary"
                  disabled={!can('exams.review') || !d.review_storage.available || !selected.length || selected.length > 100}
                  onClick={() => setBulkTo('needs_correction')}>Mark needs correction</Button>
                <Button size="sm" variant="danger"
                  disabled={!can('exams.review') || !d.review_storage.available || !selected.length || selected.length > 100}
                  onClick={() => setBulkTo('rejected')}>Reject selected</Button>
              </div>
              {blockedSelection ? <p className="text-xs text-warning">A selected topic cannot be approved: see its blockers above.</p> : null}
            </div>
            <p className="px-5 pb-4 text-xs text-muted">{d.note}</p></>)}
          </Async>
        </Card>
      ) : null}

      {openExam ? <ExamPanel examId={openExam} onClose={() => setOpenExam(null)} /> : null}
      {openTopic ? <TopicPanel topicId={openTopic} onClose={() => setOpenTopic(null)} onChanged={reloadAll} /> : null}
      <ReasonDialog open={!!bulkTo} onClose={() => setBulkTo(null)} onConfirm={bulkReview} busy={bulkBusy}
        danger={bulkTo === 'rejected'} confirmLabel={`${titleCase(bulkTo ?? '')} ${num(selected.length)} topics`}
        title={`${titleCase(bulkTo ?? '')} ${selected.length} topics?`}
        description="Each topic is decided on its own: one that cannot change is reported back, the rest are still recorded." />
    </>
  );
}
