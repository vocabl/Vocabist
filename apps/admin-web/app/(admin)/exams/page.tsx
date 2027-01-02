'use client';

import { useState } from 'react';
import { Badge, Card } from '@/components/ui/primitives';
import { DataTable, PageHeader, Tabs, type Column } from '@/components/ui/data';
import { NotAvailable } from '@/components/ui/states';
import { Async } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { adminGet } from '@/lib/client/api';
import { dateOnly, num, titleCase } from '@/lib/client/format';

type Source = { source_id: string; exam_slug: string; title?: string; publisher?: string; url?: string; license_status?: string;
  retrieved_at?: string; freshness: { stale: boolean; reason?: string } };
type QueueItem = { exam_slug: string; record_kind?: string; review_status: string; source_id?: string; source_type?: string;
  license_status?: string; word_id?: string; headword?: string; question?: string };
type Coverage = { exam_slug: string; [k: string]: unknown };

export default function ExamsPage() {
  const { can } = useAdmin();
  const [tab, setTab] = useState<'queue' | 'sources' | 'coverage'>('queue');
  const queue = useApi(tab === 'queue' ? 'exq' : null, (s) => adminGet<{ total: number; summary: { by_status: Record<string, number> }; items: QueueItem[] }>('exams/review-queue', undefined, s));
  const sources = useApi(tab === 'sources' ? 'exs' : null, (s) => adminGet<{ sources: Source[] }>('exams/sources', undefined, s));
  const coverage = useApi(tab === 'coverage' ? 'exc' : null, (s) => adminGet<{ exams: Coverage[] }>('exams/coverage', undefined, s));

  const qcols: Column<QueueItem>[] = [
    { key: 'e', header: 'Exam', cell: (i) => i.exam_slug.toUpperCase() },
    { key: 'k', header: 'Item', cell: (i) => i.headword ?? i.word_id ?? i.question ?? '—' },
    { key: 's', header: 'Review status', cell: (i) => <Badge tone={i.review_status === 'needs_correction' ? 'warning' : 'neutral'}>{titleCase(i.review_status)}</Badge> },
    { key: 't', header: 'Source type', hideOnMobile: true, cell: (i) => titleCase(i.source_type) },
    { key: 'l', header: 'Licence', hideOnMobile: true, cell: (i) => titleCase(i.license_status) },
  ];
  const scols: Column<Source>[] = [
    { key: 'e', header: 'Exam', cell: (s) => s.exam_slug.toUpperCase() },
    { key: 't', header: 'Source', cell: (s) => s.url ? <a className="text-brand hover:underline" href={s.url} target="_blank" rel="noreferrer noopener">{s.title ?? s.source_id}</a> : (s.title ?? s.source_id) },
    { key: 'l', header: 'Licence', hideOnMobile: true, cell: (s) => titleCase(s.license_status) },
    { key: 'r', header: 'Retrieved', hideOnMobile: true, cell: (s) => dateOnly(s.retrieved_at) },
    { key: 'f', header: 'Freshness', cell: (s) => s.freshness.stale ? <Badge tone="warning">Stale</Badge> : <Badge tone="success">Current</Badge> },
  ];

  if (!can('content.read')) return (<><PageHeader title="Exams" /><Card><NotAvailable reason="Your role does not include content." /></Card></>);
  return (
    <>
      <PageHeader title="Exam content" crumbs={[{ label: 'Content' }, { label: 'Exams' }]}
        description="Official sources, the review queue and coverage. Approving exam content is not available yet: it needs the persisted exam review (migration 035 and SC-07), so nothing here can mark content as verified." />
      <Tabs label="Exam sections" value={tab} onChange={setTab} tabs={[{ key: 'queue', label: 'Review queue' }, { key: 'sources', label: 'Sources' }, { key: 'coverage', label: 'Coverage' }]} />
      <Card padded={false}>
        {tab === 'queue' ? <Async state={queue} empty={(d) => !d.items.length}>{(d) => (<>
          <p className="px-5 pt-4 text-xs text-muted">{Object.entries(d.summary.by_status).map(([k, v]) => `${titleCase(k)}: ${num(v)}`).join(' · ')}</p>
          <DataTable caption="Exam review queue" columns={qcols} rows={d.items} rowKey={(i) => `${i.exam_slug}:${i.word_id ?? i.question ?? i.headword}`} /></>)}</Async>
          : tab === 'sources' ? <Async state={sources}>{(d) => <DataTable caption="Exam sources" columns={scols} rows={d.sources} rowKey={(s) => s.source_id} />}</Async>
          : <Async state={coverage}>{(d) => (
            <ul className="divide-y divide-border">{d.exams.map((e) => (
              <li key={e.exam_slug} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
                <span className="font-medium">{e.exam_slug.toUpperCase()}</span>
                <span className="text-xs text-muted">{Object.entries(e).filter(([k, v]) => k !== 'exam_slug' && typeof v !== 'object').slice(0, 6).map(([k, v]) => `${titleCase(k)}: ${String(v)}`).join(' · ')}</span>
              </li>))}</ul>)}</Async>}
      </Card>
    </>
  );
}
