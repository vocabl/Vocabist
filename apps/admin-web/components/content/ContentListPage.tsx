'use client';

import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { Badge, Card, Select, StatusBadge } from '@/components/ui/primitives';
import { DataTable, PageHeader, Pagination, SearchBox, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows } from '@/components/ui/states';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { adminGet } from '@/lib/client/api';
import { CONTENT_STATUSES, countByStatus, filterRows, LEVELS, page } from '@/lib/client/content';
import { qualityText, statusLabel, titleCase } from '@/lib/client/format';
import type { AdminComparison, AdminScenario } from '@/types/api';

const LIMIT = 25;
type Kind = 'scenarios' | 'comparisons';
type Row = AdminScenario | AdminComparison;

const COPY: Record<Kind, { title: string; description: string; route: string; noun: string }> = {
  scenarios: { title: 'Real-world English', route: '/situations', noun: 'situations',
    description: 'Situations with dialogue, questions and reply tasks. AI-drafted situations need a person’s review before they are published.' },
  comparisons: { title: 'Confused words', route: '/comparisons', noun: 'comparison sets',
    description: 'Sets such as “borrow or lend?” with meanings, examples, typical mistakes and an exercise.' },
};

export function ContentListPage({ kind }: { kind: Kind }) {
  const router = useRouter();
  const params = useSearchParams();
  const copy = COPY[kind];
  const initialStatus = params?.get('status') ?? '';
  const [status, setStatus] = useState<string>(CONTENT_STATUSES.includes(initialStatus as never) ? initialStatus : '');
  const [search, setSearch] = useState('');
  const [level, setLevel] = useState('');
  const [category, setCategory] = useState('');
  const [offset, setOffset] = useState(0);
  const q = useDebounced(search, 250);
  useEffect(() => setOffset(0), [status, q, level, category]);

  const data = useApi(kind, async (s) => {
    const r = await adminGet<{ scenarios?: AdminScenario[]; comparisons?: AdminComparison[] }>(kind, undefined, s);
    return (kind === 'scenarios' ? r.scenarios : r.comparisons) ?? [];
  });
  const rows: Row[] = useMemo(() => data.data ?? [], [data.data]);
  const counts = countByStatus(rows);
  const categories = useMemo(() => kind === 'scenarios'
    ? [...new Map((rows as AdminScenario[]).map((r) => [r.category, r.category_label ?? titleCase(r.category)])).entries()].sort((a, b) => a[1].localeCompare(b[1]))
    : [], [rows, kind]);
  const filtered = filterRows(rows, { q, status, level, category }, (r) => kind === 'comparisons'
    ? `${(r as AdminComparison).headwords.join(' ')} ${(r as AdminComparison).summary}` : (r as AdminScenario).objective,
  kind === 'scenarios' ? (r) => (r as AdminScenario).category : undefined);

  const cols: Column<Row>[] = [
    { key: 'title', header: kind === 'scenarios' ? 'Situation' : 'Comparison', cell: (r) => (
      <div>
        <p className="font-medium text-ink">{r.title}</p>
        <p className="line-clamp-1 text-xs text-muted">{kind === 'scenarios' ? (r as AdminScenario).objective : (r as AdminComparison).headwords.join(' · ')}</p>
      </div>
    ) },
    { key: 'level', header: 'Level', cell: (r) => <Badge tone="brand">{r.level}</Badge> },
    ...(kind === 'scenarios' ? [{ key: 'cat', header: 'Category', hideOnMobile: true,
      cell: (r: Row) => (r as AdminScenario).category_label ?? titleCase((r as AdminScenario).category) }] : []),
    { key: 'status', header: 'Status', cell: (r) => <StatusBadge status={r.status} /> },
    { key: 'checks', header: 'Checks', hideOnMobile: true, cell: (r) => {
      const b = (r.quality?.blocking ?? []).filter((c) => c !== 'AI_NOT_REVIEWED');
      return b.length ? <span className="text-xs text-danger" title={b.map(qualityText).join('\n')}>{b.length} blocking</span>
        : r.provenance === 'AI_GENERATED' && r.status !== 'PUBLISHED' ? <span className="text-xs text-on-warning-soft">Needs review</span>
          : <span className="text-xs text-success">OK</span>;
    } },
  ];

  const filtering = !!(q || level || category);
  return (
    <>
      <PageHeader title={copy.title} description={copy.description} crumbs={[{ label: 'Overview', href: '/' }, { label: copy.title }]} />
      <Tabs label="Status" value={status || 'ALL'} onChange={(k) => setStatus(k === 'ALL' ? '' : k)}
        tabs={[{ key: 'ALL', label: 'All', count: rows.length }, ...CONTENT_STATUSES.map((s) => ({ key: s, label: statusLabel(s), count: counts[s] ?? 0 }))]} />
      <Card padded={false}>
        <div className="flex flex-col gap-3 border-b border-border p-4 sm:flex-row sm:flex-wrap sm:items-center">
          <SearchBox value={search} onChange={setSearch} placeholder={kind === 'scenarios' ? 'Search titles and objectives' : 'Search titles and words'}
            label={`Search ${copy.noun}`} />
          <Select aria-label="CEFR level" value={level} onChange={(e) => setLevel(e.target.value)} className="sm:w-36">
            <option value="">All levels</option>{LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
          </Select>
          {kind === 'scenarios' ? (
            <Select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)} className="sm:w-56">
              <option value="">All categories</option>{categories.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </Select>
          ) : null}
        </div>
        {data.loading && !data.data ? <LoadingRows /> : data.error ? (
          <ErrorState error={data.error} onRetry={data.reload}
            title={data.error.status === 503 ? 'Not available on this backend' : 'This could not be loaded'} />
        ) : !filtered.length ? (
          <EmptyState title={filtering ? `No matching ${copy.noun}` : `No ${copy.noun} ${status ? `with status “${statusLabel(status)}”` : 'stored yet'}`}
            description={filtering ? 'Try another search or clear the filters.' : 'Imported library drafts appear here as “Pending review”.'} />
        ) : (
          <>
            <DataTable caption={copy.title} columns={cols} rows={page(filtered, offset, LIMIT)} rowKey={(r) => r.id}
              onRowClick={(r) => router.push(`${copy.route}/${encodeURIComponent(r.id)}`)} />
            <Pagination offset={offset} limit={LIMIT} total={filtered.length} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  );
}
