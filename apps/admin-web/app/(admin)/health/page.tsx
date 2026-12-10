'use client';

import { RotateCw } from 'lucide-react';
import { Button, Card, HealthBadge, Skeleton } from '@/components/ui/primitives';
import { DataTable, PageHeader, StatCard, type Column } from '@/components/ui/data';
import { ErrorState } from '@/components/ui/states';
import { useApi } from '@/hooks/useApi';
import { adminGet, request } from '@/lib/client/api';
import { dateTime, num } from '@/lib/client/format';
import type { Health, ModelInfo, ProviderItem, ProviderReadiness } from '@/types/api';

export default function HealthPage() {
  const health = useApi('health', (s) => request<Health>('/api/health', { signal: s }));
  const ready = useApi('readiness', (s) => adminGet<ProviderReadiness>('providers/readiness', undefined, s));
  const models = useApi('models', (s) => adminGet<{ models: ModelInfo[] }>('ai/models', undefined, s));
  const h = health.data;
  const reloadAll = () => { health.reload(); ready.reload(); models.reload(); };

  const pCols: Column<ProviderItem>[] = [
    { key: 'label', header: 'Service', cell: (p) => <span className="font-medium text-ink">{p.label}</span> },
    { key: 'state', header: 'Status', cell: (p) => <HealthBadge state={p.configured ? 'ok' : 'bad'} okText="Configured" badText="Not configured" /> },
    { key: 'affects', header: 'Affects', hideOnMobile: true, cell: (p) => p.affects.join(', ') || '—' },
    { key: 'without', header: 'Without it', hideOnMobile: true, cell: (p) => <span className="text-xs">{p.without_it}</span> },
  ];
  const mCols: Column<ModelInfo>[] = [
    { key: 'name', header: 'Model', cell: (m) => <div><p className="font-medium text-ink">{m.display_name}</p><p className="text-xs text-muted">{m.provider}</p></div> },
    { key: 'status', header: 'Status', cell: (m) => <HealthBadge state={!m.enabled ? 'unknown' : m.status === 'healthy' || m.status === 'available' ? 'ok'
      : m.status === 'unconfigured' || m.status === 'unknown' ? 'unknown' : 'bad'} okText={m.status} badText={m.status} unknownText={m.enabled ? m.status : 'Disabled'} /> },
    { key: 'last', header: 'Last success', hideOnMobile: true, cell: (m) => dateTime(m.last_success) },
    { key: 'fail', header: 'Failures', hideOnMobile: true, cell: (m) => num(m.failure_count ?? 0) },
  ];

  return (
    <>
      <PageHeader title="Platform health" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Platform health' }]}
        description="Live checks of the Vocabist backend. Settings are shown by name only; no value is ever displayed."
        actions={<Button variant="secondary" icon={<RotateCw className="h-4 w-4" aria-hidden />} onClick={reloadAll}>Refresh</Button>} />

      {health.error ? <Card><ErrorState error={health.error} onRetry={health.reload} /></Card> : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {health.loading || !h ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />) : (
            <>
              <StatCard label="API liveness" value={<HealthBadge state={h.liveness.ok ? 'ok' : 'bad'} okText="Serving" badText={h.liveness.reachable ? 'Error' : 'Unreachable'} />}
                hint={h.liveness.latency_ms != null ? `${num(h.liveness.latency_ms)} ms from the admin server` : undefined} />
              <StatCard label="API readiness" value={<HealthBadge state={h.readiness.ok ? 'ok' : 'bad'} okText="Ready" badText="Degraded" />}
                hint={h.readiness.latency_ms != null ? `${num(h.readiness.latency_ms)} ms` : undefined} />
              <StatCard label="Database" value={<HealthBadge state={h.readiness.database === null ? 'unknown' : h.readiness.database ? 'ok' : 'bad'}
                okText="Reachable" badText="Unreachable" />} hint="As reported by /readyz" />
              <StatCard label="Admin API" value={<HealthBadge state={h.admin_api_reachable ? 'ok' : 'bad'} okText="Authorised" badText="Refused" />}
                hint={`Checked ${dateTime(h.checked_at)}`} />
            </>
          )}
        </div>
      )}

      <Card className="mt-6" title="External services" padded={false}>
        {ready.loading && !ready.data ? <div className="p-5"><Skeleton className="h-40" /></div> : ready.error ? <ErrorState error={ready.error} onRetry={ready.reload} /> : (
          <>
            <p className="px-5 pt-4 text-sm text-muted">{ready.data!.summary.configured} of {ready.data!.summary.total} configured. {ready.data!.note}</p>
            <DataTable caption="External services" columns={pCols} rows={ready.data!.providers} rowKey={(p) => p.id} />
          </>
        )}
      </Card>

      <Card className="mt-6" title="AI models" padded={false}>
        {models.loading && !models.data ? <div className="p-5"><Skeleton className="h-40" /></div> : models.error ? <ErrorState error={models.error} onRetry={models.reload} />
          : <DataTable caption="AI models" columns={mCols} rows={models.data!.models} rowKey={(m) => m.key} />}
      </Card>
      <p className="mt-4 text-xs text-muted">Speech scoring (Azure) appears under External services when the backend reports it. Service error logs are not exposed by the backend.</p>
    </>
  );
}
