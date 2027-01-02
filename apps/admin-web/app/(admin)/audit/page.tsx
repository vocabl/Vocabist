'use client';

import { useState } from 'react';
import { Badge, Button, Card, Input, Select } from '@/components/ui/primitives';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { adminGet } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { AuditEntry } from '@/types/admin2';

const LIMIT = 50;
const SOURCES = ['admin', 'content', 'billing', 'ai', 'moderation', 'support'];
const TONE: Record<string, 'success' | 'danger' | 'neutral' | 'accent'> = { succeeded: 'success', refused: 'danger', failed: 'danger', requested: 'neutral', observed: 'accent' };

export default function AuditPage() {
  const { can } = useAdmin();
  const [f, setF] = useState({ source: '', actor: '', action: '', subject_id: '' });
  const [offset, setOffset] = useState(0);
  const df = useDebounced(f, 300);
  const key = JSON.stringify({ ...df, offset });
  const list = useApi(can('audit.read') ? `audit:${key}` : null, (s) => adminGet<{ entries: AuditEntry[]; sources: string[]; note: string }>('audit',
    { source: df.source || undefined, actor: df.actor || undefined, action: df.action || undefined, subject_id: df.subject_id || undefined, offset, limit: LIMIT }, s));
  const set = (k: keyof typeof f, v: string) => { setF({ ...f, [k]: v }); setOffset(0); };

  const cols: Column<AuditEntry>[] = [
    { key: 'at', header: 'When', cell: (e) => <span className="whitespace-nowrap">{dateTime(e.at)}</span> },
    { key: 'a', header: 'Action', cell: (e) => <div><code className="text-xs text-ink">{e.action}</code><p className="text-xs text-muted">{titleCase(e.source)}</p></div> },
    { key: 'actor', header: 'Actor', cell: (e) => <code className="text-xs">{e.actor}</code> },
    { key: 't', header: 'Target', hideOnMobile: true, cell: (e) => <span className="text-xs">{e.subject_type}{e.subject_id ? <code className="ml-1">{e.subject_id}</code> : null}</span> },
    { key: 'r', header: 'Result', cell: (e) => <Badge tone={TONE[e.result] ?? 'neutral'}>{titleCase(e.result)}</Badge> },
    { key: 'why', header: 'Reason', hideOnMobile: true, cell: (e) => e.reason ?? '—' },
  ];

  if (!can('audit.read')) return (<><PageHeader title="Audit log" /><Card><NotAvailable reason="Your role does not include the audit log." /></Card></>);
  return (
    <>
      <PageHeader title="Audit log" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Audit log' }]}
        description="Administrative history from the append-only admin log and the existing content, billing, AI settings and moderation audit tables, limited to your role." />
      <Card padded={false}>
        <div className="grid gap-2 border-b border-border p-4 sm:grid-cols-4">
          <div><label htmlFor="au-src" className="sr-only">Source</label><Select id="au-src" value={f.source} onChange={(e) => set('source', e.target.value)}>
            <option value="">All my sources</option>{SOURCES.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}</Select></div>
          <div><label htmlFor="au-actor" className="sr-only">Actor user ID</label><Input id="au-actor" placeholder="Actor user ID" value={f.actor} onChange={(e) => set('actor', e.target.value.trim())} /></div>
          <div><label htmlFor="au-action" className="sr-only">Action prefix</label><Input id="au-action" placeholder="Action, e.g. entitlements." value={f.action} onChange={(e) => set('action', e.target.value.trim().toLowerCase())} /></div>
          <div><label htmlFor="au-subj" className="sr-only">Target ID</label><Input id="au-subj" placeholder="Target ID" value={f.subject_id} onChange={(e) => set('subject_id', e.target.value.trim())} /></div>
        </div>
        {list.loading && !list.data ? <div className="p-5"><LoadingRows /></div> : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
          : list.data?.entries.length ? <DataTable caption="Audit entries" columns={cols} rows={list.data.entries} rowKey={(e) => `${e.source}:${e.source_id}`} />
          : <EmptyState title="No recorded entries match" />}
        <div className="flex items-center justify-between border-t border-border px-5 py-3 text-sm">
          <p className="text-xs text-muted">{list.data?.note}</p>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>Newer</Button>
            <Button size="sm" variant="secondary" disabled={(list.data?.entries.length ?? 0) < LIMIT} onClick={() => setOffset(offset + LIMIT)}>Older</Button>
          </div>
        </div>
      </Card>
    </>
  );
}
