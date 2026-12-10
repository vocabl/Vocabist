'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { Badge, Card, Select, StatusBadge } from '@/components/ui/primitives';
import { DataTable, PageHeader, Pagination, SearchBox, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows } from '@/components/ui/states';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { adminGet } from '@/lib/client/api';
import { LEVELS } from '@/lib/client/content';
import { qualityText, titleCase } from '@/lib/client/format';
import type { Word, WordList } from '@/types/api';

type Tab = 'REVIEW' | 'PUBLISHED' | 'DRAFT' | 'ARCHIVED';
const LIMIT = 25;

export default function VocabularyPage() {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>('REVIEW');
  const [search, setSearch] = useState('');
  const [cefr, setCefr] = useState('');
  const [entry, setEntry] = useState('');
  const [provenance, setProvenance] = useState('');
  const [offset, setOffset] = useState(0);
  const q = useDebounced(search.trim(), 350);
  useEffect(() => setOffset(0), [tab, q, cefr, entry, provenance]);

  const review = tab === 'REVIEW';
  const key = JSON.stringify([tab, q, cefr, entry, provenance, offset]);
  const list = useApi(key, (s) => review
    ? adminGet<WordList>('vocabulary/review', { search: q, cefr, entry_type: entry, provenance, offset, limit: LIMIT }, s)
    : adminGet<WordList>('vocabulary/all', { status: tab, search: q, offset, limit: LIMIT }, s));

  const cols: Column<Word>[] = [
    { key: 'headword', header: 'Word', cell: (w) => (
      <div>
        <p className="font-medium text-ink">{w.headword}</p>
        <p className="line-clamp-1 text-xs text-muted">{w.simple_definition ?? w.easy_meaning ?? 'No definition'}</p>
      </div>
    ) },
    { key: 'cefr', header: 'Level', cell: (w) => w.cefr ? <Badge tone="brand">{w.cefr}</Badge> : '—' },
    { key: 'pos', header: 'Type', hideOnMobile: true, cell: (w) => titleCase(w.entry_type && w.entry_type !== 'word' ? w.entry_type : w.part_of_speech) },
    { key: 'prov', header: 'Source', hideOnMobile: true, cell: (w) => <span className="text-xs">{titleCase(w.provenance)}</span> },
    { key: 'quality', header: 'Checks', hideOnMobile: true, cell: (w) => {
      const b = w.quality?.blocking ?? [];
      if (!w.quality) return <StatusBadge status={w.status} />;
      return b.length ? <span className="text-xs text-danger" title={b.map(qualityText).join('\n')}>{b.length} blocking</span>
        : <span className="text-xs text-success">Ready to review</span>;
    } },
  ];

  return (
    <>
      <PageHeader title="Vocabulary" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Vocabulary' }]}
        description="Words, phrasal verbs, idioms and expressions. Drafts reach learners only after review and publishing." />
      <Tabs label="Status" value={tab} onChange={setTab}
        tabs={[{ key: 'REVIEW', label: 'Pending review' }, { key: 'PUBLISHED', label: 'Published' }, { key: 'DRAFT', label: 'Draft' }, { key: 'ARCHIVED', label: 'Archived' }]} />
      <Card padded={false}>
        <div className="flex flex-col gap-3 border-b border-border p-4 sm:flex-row sm:flex-wrap sm:items-center">
          <SearchBox value={search} onChange={setSearch} placeholder="Search headwords" label="Search vocabulary" />
          {review ? (
            <>
              <Select aria-label="CEFR level" value={cefr} onChange={(e) => setCefr(e.target.value)} className="sm:w-36">
                <option value="">All levels</option>{LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
              </Select>
              <Select aria-label="Entry type" value={entry} onChange={(e) => setEntry(e.target.value)} className="sm:w-44">
                <option value="">All entry types</option>
                <option value="word">Words</option><option value="phrasal_verb">Phrasal verbs</option>
                <option value="idiom">Idioms</option><option value="expression">Expressions</option>
              </Select>
              <Select aria-label="Source" value={provenance} onChange={(e) => setProvenance(e.target.value)} className="sm:w-44">
                <option value="">All sources</option><option value="AI_GENERATED">AI-generated</option>
                <option value="CURATED">Curated</option><option value="ADMIN">Admin</option>
              </Select>
            </>
          ) : <p className="text-xs text-muted">Level and type filters apply to the review queue (backend capability).</p>}
        </div>
        {list.loading && !list.data ? <LoadingRows /> : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
          : !list.data?.words.length ? (
            <EmptyState title={q || cefr || entry || provenance ? 'No matching words' : review ? 'Nothing is waiting for review' : 'No words here'}
              description={q || cefr || entry || provenance ? 'Try another search or clear the filters.' : undefined} />
          ) : (
            <>
              <DataTable caption="Vocabulary" columns={cols} rows={list.data.words} rowKey={(w) => w.id}
                onRowClick={(w) => router.push(`/vocabulary/${encodeURIComponent(w.id)}`)} />
              <Pagination offset={offset} limit={LIMIT} total={list.data.total} onChange={setOffset} />
              {list.data.scan_complete === false ? (
                <p className="px-5 pb-3 text-xs text-muted">Type and check filters cover the newest {list.data.scanned} matching words (backend limit).</p>
              ) : null}
            </>
          )}
      </Card>
    </>
  );
}
