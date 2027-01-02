'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { Badge, Button, Card, Checkbox, Select, StatusBadge } from '@/components/ui/primitives';
import { DataTable, PageHeader, Pagination, SearchBox, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { ReasonDialog } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { LEVELS } from '@/lib/client/content';
import { qualityText, titleCase } from '@/lib/client/format';
import type { Word, WordList } from '@/types/api';

type Tab = 'REVIEW' | 'DRAFT' | 'PUBLISHED' | 'ARCHIVED';
const LIMIT = 25;
type BulkResult = {
  published?: number; rejected?: number; failed?: number;
  errors?: { id: string; error: string }[];
  skipped?: { id: string; status?: string }[];
};

export default function VocabularyPage() {
  const router = useRouter();
  const toast = useToast();
  const { can } = useAdmin();
  const [tab, setTab] = useState<Tab>('REVIEW');
  const [search, setSearch] = useState('');
  const [cefr, setCefr] = useState('');
  const [entry, setEntry] = useState('');
  const [provenance, setProvenance] = useState('');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<'publish' | 'reject' | null>(null);
  const [lastFailed, setLastFailed] = useState<string[]>([]);
  const q = useDebounced(search.trim(), 350);
  useEffect(() => { setOffset(0); setSelected([]); setLastFailed([]); }, [tab, q, cefr, entry, provenance]);

  const queue = tab === 'REVIEW' || tab === 'DRAFT';
  const key = JSON.stringify([tab, q, cefr, entry, provenance, offset]);
  const list = useApi(key, (s) => tab === 'REVIEW'
    ? adminGet<WordList>('vocabulary/review', { search: q, cefr, entry_type: entry, provenance, offset, limit: LIMIT }, s)
    : adminGet<WordList>('vocabulary/all', { status: tab, search: q, offset, limit: LIMIT }, s));

  const pageIds = (list.data?.words ?? []).map((w) => w.id);
  const pageSelected = pageIds.length > 0 && pageIds.every((id) => selected.includes(id));
  const toggle = (id: string) => setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));

  const run = async (kind: 'publish' | 'reject', ids: string[], reason: string) => {
    if (!ids.length || busy) return;
    setBusy(true);
    try {
      const body = kind === 'publish'
        ? { word_ids: ids, confirm: ids.length, reviewed: true }
        : { word_ids: ids, confirm: ids.length, reason };
      const path = kind === 'publish' ? 'vocabulary/bulk-approve' : 'vocabulary/bulk-reject';
      const r = await adminSend<BulkResult>('POST', path, body);
      const failed = [...(r.errors ?? []).map((e) => e.id), ...(r.skipped ?? []).map((e) => e.id)];
      const ok = kind === 'publish' ? (r.published ?? 0) : (r.rejected ?? 0);
      setLastFailed(failed);
      setSelected(failed);
      toast.show(failed.length
        ? `${ok} done, ${failed.length} not changed. Those rows stay selected.`
        : `${ok} ${kind === 'publish' ? 'published' : 'returned'}.`, failed.length ? 'error' : 'success');
      setConfirm(null);
      list.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The bulk action was not applied.', 'error');
    } finally { setBusy(false); }
  };

  const cols: Column<Word>[] = [
    ...(queue && can('content.bulk') ? [{
      key: 'sel', header: 'Select',
      cell: (w: Word) => (
        <span onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
          <Checkbox id={`sel-${w.id}`} checked={selected.includes(w.id)} label={`Select ${w.headword}`} onChange={() => toggle(w.id)} />
        </span>
      ),
    } satisfies Column<Word>] : []),
    { key: 'headword', header: 'Word', cell: (w) => (
      <div>
        <p className="font-medium text-ink">{w.headword}</p>
        <p className="line-clamp-1 text-xs text-muted">{w.simple_definition ?? w.easy_meaning ?? 'No definition'}</p>
      </div>
    ) },
    { key: 'cefr', header: 'Level', cell: (w) => (w.cefr ? <Badge tone="brand">{w.cefr}</Badge> : '—') },
    { key: 'pos', header: 'Type', hideOnMobile: true, cell: (w) => titleCase(w.entry_type && w.entry_type !== 'word' ? w.entry_type : w.part_of_speech) },
    { key: 'prov', header: 'Source', hideOnMobile: true, cell: (w) => <span className="text-xs">{titleCase(w.provenance)}</span> },
    { key: 'quality', header: 'Checks', hideOnMobile: true, cell: (w) => {
      const b = w.quality?.blocking ?? [];
      if (!w.quality) return <StatusBadge status={w.status} />;
      return b.length
        ? <span className="text-xs text-danger" title={b.map(qualityText).join('\n')}>{b.length} blocking</span>
        : <span className="text-xs text-success">Ready to review</span>;
    } },
  ];

  return (
    <>
      <PageHeader title="Vocabulary" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Vocabulary' }]}
        description="Drafts reach learners only after a person reviews them and they pass the existing publish checks." />
      <Tabs label="Status" value={tab} onChange={setTab}
        tabs={[{ key: 'REVIEW', label: 'Pending review' }, { key: 'DRAFT', label: 'Draft' }, { key: 'PUBLISHED', label: 'Published' }, { key: 'ARCHIVED', label: 'Archived' }]} />
      <Card padded={false}>
        <div className="flex flex-col gap-3 border-b border-border p-4 sm:flex-row sm:flex-wrap sm:items-center">
          <SearchBox value={search} onChange={setSearch} placeholder="Search headwords" label="Search vocabulary" />
          {tab === 'REVIEW' ? (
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
          ) : <p className="text-xs text-muted">Level and type filters apply to the pending-review queue.</p>}
        </div>
        {queue && can('content.bulk') && pageIds.length ? (
          <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-3" role="toolbar" aria-label="Bulk review">
            <Checkbox id="select-page" checked={pageSelected} label="Select this page"
              onChange={() => setSelected((cur) => (pageSelected ? cur.filter((id) => !pageIds.includes(id)) : [...new Set([...cur, ...pageIds])]))} />
            <span className="text-sm text-ink">{selected.length} selected</span>
            <Button size="sm" variant="secondary" onClick={() => setSelected([])} disabled={!selected.length}>Clear</Button>
            <Button size="sm" onClick={() => setConfirm('publish')} disabled={!selected.length || busy}>Publish selected</Button>
            <Button size="sm" variant="secondary" onClick={() => setConfirm('reject')} disabled={!selected.length || busy}>Return for correction</Button>
            {lastFailed.length ? <Button size="sm" variant="secondary" onClick={() => setSelected(lastFailed)}>Retry {lastFailed.length} failed</Button> : null}
            <p className="w-full text-xs text-muted">This selects the current page only (at most {LIMIT}), not every word matching the filter.</p>
          </div>
        ) : null}
        {list.loading && !list.data ? <LoadingRows /> : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
          : !list.data?.words.length ? (
            <EmptyState title={q || cefr || entry || provenance ? 'No matching words' : queue ? 'Nothing is waiting for review' : 'No words here'} />
          ) : (
            <>
              <DataTable caption="Vocabulary" columns={cols} rows={list.data.words} rowKey={(w) => w.id}
                onRowClick={(w) => router.push(`/vocabulary/${encodeURIComponent(w.id)}`)} />
              <Pagination offset={offset} limit={LIMIT} total={list.data.total} onChange={setOffset} />
            </>
          )}
      </Card>
      <ReasonDialog open={confirm === 'publish'} min={0} onClose={() => setConfirm(null)} busy={busy} confirmLabel="Publish those that pass"
        title={`Publish ${selected.length} selected word${selected.length === 1 ? '' : 's'}?`}
        description="Each word is checked on the server. Words that are not ready stay unpublished."
        onConfirm={async () => { await run('publish', selected, ''); }} />
      <ReasonDialog open={confirm === 'reject'} onClose={() => setConfirm(null)} busy={busy} danger confirmLabel="Return selected"
        title={`Return ${selected.length} word${selected.length === 1 ? '' : 's'}?`}
        description="Review and draft words are archived with your reason. Published words are skipped and stay selected."
        onConfirm={async (reason) => { await run('reject', selected, reason); }} />
    </>
  );
}
