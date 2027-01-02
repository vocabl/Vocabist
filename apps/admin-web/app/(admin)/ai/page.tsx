'use client';

import { useState } from 'react';
import { Badge, Card, HealthBadge, Skeleton } from '@/components/ui/primitives';
import { DataTable, Facts, PageHeader, StatCard, Tabs, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, NotAvailable } from '@/components/ui/states';
import { Timeline } from '@/components/admin2/common';
import { useApi } from '@/hooks/useApi';
import { adminGet } from '@/lib/client/api';
import ModelHealthTab from './ModelHealth';
import { dateOnly, dateTime, metricLabel, ms, num, pct, titleCase } from '@/lib/client/format';
import type {
  AiBenchmark, AiBenchmarkModel, AiBudget, AiHealth, AiProviderGroup, Lifecycle, ModelInfo, RouteInfo, UsageAgg, UsageBucket,
} from '@/types/api';

type Tab = 'models' | 'routing' | 'usage' | 'providers' | 'health' | 'benchmark' | 'audit' | 'raman';

const TABS: { key: Tab; label: string }[] = [
  { key: 'models', label: 'Models' }, { key: 'routing', label: 'Routing' }, { key: 'usage', label: 'Usage' },
  { key: 'providers', label: 'Providers & health' }, { key: 'health', label: 'Model health' }, { key: 'benchmark', label: 'Benchmark' },
  { key: 'audit', label: 'Settings history' }, { key: 'raman', label: 'Raman' },
];

const LIFECYCLE_TONE: Record<Lifecycle, 'success' | 'neutral' | 'warning' | 'danger'> = {
  active: 'success', inactive: 'neutral', experimental: 'warning', retired: 'danger',
};

function Loading() {
  return <div className="p-5"><Skeleton className="h-40" /></div>;
}

function LifecycleBadge({ value }: { value: Lifecycle | undefined }) {
  return value ? <Badge tone={LIFECYCLE_TONE[value]}>{titleCase(value)}</Badge> : <span className="text-muted">—</span>;
}

// --------------------------------------------------------------------------- models
function ModelsTab() {
  const q = useApi('ai-models', (s) => adminGet<{ models: ModelInfo[] }>('ai/models', undefined, s));
  const cols: Column<ModelInfo>[] = [
    { key: 'name', header: 'Model', cell: (m) => (
      <div>
        <p className="font-medium text-ink">{m.display_name} {m.protected ? <Badge tone="accent">Protected</Badge> : null}</p>
        <p className="text-xs text-muted">{m.model_id}</p>
        {m.family ? <p className="text-xs text-muted">{m.family}</p> : null}
      </div>
    ) },
    { key: 'life', header: 'Lifecycle', cell: (m) => (
      <div className="space-y-1">
        <LifecycleBadge value={m.lifecycle} />
        <p className="text-xs text-muted">{m.enabled ? 'Enabled' : 'Off'}</p>
      </div>
    ) },
    { key: 'cap', header: 'Capabilities', hideOnMobile: true, cell: (m) => m.capabilities.map(titleCase).join(', ') },
    { key: 'bench', header: 'Benchmark', cell: (m) => m.benchmark_score && m.benchmark_score.value !== null ? (
      <div>
        <p className="font-medium text-ink tabular-nums">{m.benchmark_score.value}</p>
        <p className="text-xs text-muted">{metricLabel(m.benchmark_score.metric)}</p>
        <p className="text-xs text-muted">{dateOnly(m.benchmark_date)}</p>
      </div>
    ) : <span className="text-muted">Not measured</span> },
    { key: 'lat', header: 'Latency (median / p95)', hideOnMobile: true, cell: (m) => m.latency_ms
      ? `${ms(m.latency_ms.median)} / ${ms(m.latency_ms.p95)}` : '—' },
    { key: 'rel', header: 'Reliability', hideOnMobile: true, cell: (m) => {
      const r = m.reliability;
      if (!r) return '—';
      const answered = r.http_calls && r.http_calls > 0 ? `${pct((100 * (r.http_ok ?? 0)) / r.http_calls)} answered (${num(r.http_calls)} calls)` : null;
      const valid = typeof r.valid_output === 'number' && r.valid_output_of ? `${r.valid_output} of ${r.valid_output_of} valid vocabulary outputs` : null;
      return answered || valid ? <div className="text-xs"><p>{answered ?? ''}</p><p>{valid ?? ''}</p></div> : '—';
    } },
    { key: 'to', header: 'Timeout', hideOnMobile: true, cell: (m) => (typeof m.timeout_s === 'number' ? `${m.timeout_s} s` : '—') },
  ];
  return (
    <Card title="Registered models" padded={false}>
      {q.loading && !q.data ? <Loading /> : q.error ? <ErrorState error={q.error} onRetry={q.reload} />
        : <DataTable caption="Registered models" columns={cols} rows={q.data!.models} rowKey={(m) => m.key} />}
      <p className="px-5 pb-4 pt-2 text-xs text-muted">
        Benchmark figures are Phase 1 measurements on Vocabist&apos;s own prompts, not guarantees. Experimental models answer on the
        provider&apos;s hosted endpoint but are off by default and in no default route. Enable or disable a model in Settings.
      </p>
    </Card>
  );
}

// --------------------------------------------------------------------------- routing
function chainText(r: RouteInfo): string {
  if (!r.chain_detail || r.chain_detail.length === 0) return r.chain.join(' → ') || '—';
  return r.chain_detail.map((c) => (c.role === 'primary' ? `★ ${c.key}` : c.key)).join(' → ');
}

function RoutingTab() {
  const q = useApi('ai-routing', (s) => adminGet<{ routing: RouteInfo[]; tasks: string[] }>('ai/routing', undefined, s));
  const cols: Column<RouteInfo>[] = [
    { key: 'task', header: 'Workload', cell: (r) => <span className="font-medium text-ink">{titleCase(r.task)}</span> },
    { key: 'chain', header: 'Primary → fallbacks', cell: (r) => chainText(r) },
    { key: 'to', header: 'Timeouts', hideOnMobile: true, cell: (r) => (r.chain_detail && r.chain_detail.length
      ? r.chain_detail.map((c) => (typeof c.timeout_s === 'number' ? `${c.timeout_s} s` : '—')).join(' / ') : '—') },
    { key: 'retry', header: 'Retry policy', hideOnMobile: true, cell: (r) => (r.policy ? (
      <span className="text-xs">
        {r.policy.fallback ? 'Falls back' : 'No fallback'}; {r.policy.retries ?? 'default'} retries, backoff capped at {r.policy.backoff_max_s} s
      </span>
    ) : '—') },
    { key: 'val', header: 'Output check', hideOnMobile: true, cell: (r) => (r.policy ? titleCase(r.policy.output_validation) : '—') },
    { key: 'saved', header: 'Saved', hideOnMobile: true, cell: (r) => (r.version
      ? <span className="text-xs">v{r.version}{r.updated_by ? ` by ${r.updated_by}` : ''}{r.updated_at ? `, ${dateTime(r.updated_at)}` : ''}</span>
      : <span className="text-xs text-muted">code default</span>) },
    { key: 'state', header: 'State', cell: (r) => (
      <HealthBadge state={r.invalid_models.length ? 'bad' : r.enabled ? 'ok' : 'unknown'}
        okText={r.is_override ? 'Custom' : 'Default'} badText="Invalid model" unknownText="Disabled" />
    ) },
  ];
  return (
    <Card title="Task routing" padded={false}>
      {q.loading && !q.data ? <Loading /> : q.error ? <ErrorState error={q.error} onRetry={q.reload} />
        : <DataTable caption="Task routing" columns={cols} rows={q.data!.routing} rowKey={(r) => r.task} />}
      <p className="px-5 pb-4 pt-2 text-xs text-muted">
        Read-only here. A routing change is made in the mobile admin (it validates the chain and records who changed it).
        A fallback is only used on timeouts, rate limits, provider errors and malformed output; every fallback is logged and shown in usage.
      </p>
    </Card>
  );
}

// --------------------------------------------------------------------------- usage
type UsageRow = UsageBucket & { model: string };

function UsageTab() {
  const q = useApi('ai-usage', (s) => adminGet<UsageAgg>('ai/usage', undefined, s));
  const budgets = useApi('ai-budgets', (s) => adminGet<{ budgets: AiBudget[]; note: string }>('ai/budgets', undefined, s));
  const u = q.data;
  const rows: UsageRow[] = u?.by_model_detail ? Object.entries(u.by_model_detail).map(([model, b]) => ({ model, ...b })) : [];
  const cols: Column<UsageRow>[] = [
    { key: 'm', header: 'Model', cell: (r) => <span className="font-medium text-ink">{r.model}</span> },
    { key: 'c', header: 'Calls', cell: (r) => `${num(r.calls)} (${num(r.failed)} failed)` },
    { key: 'sr', header: 'Success', cell: (r) => pct(r.success_rate) },
    { key: 'fb', header: 'As fallback', hideOnMobile: true, cell: (r) => num(r.fallback_calls) },
    { key: 'rt', header: 'Retries', hideOnMobile: true, cell: (r) => num(r.retries) },
    { key: 'rl', header: 'Rate limits', hideOnMobile: true, cell: (r) => num(r.rate_limit_events) },
    { key: 'tr', header: 'Tokens reported', cell: (r) => num(r.total_tokens_reported) },
    { key: 'te', header: 'Tokens estimated', hideOnMobile: true, cell: (r) => num(r.tokens_estimated) },
    { key: 'l', header: 'Avg latency', hideOnMobile: true, cell: (r) => ms(r.avg_latency_ms) },
  ];
  const bCols: Column<AiBudget>[] = [
    { key: 't', header: 'Workload', cell: (b) => titleCase(b.task) },
    { key: 'l', header: 'Daily limit', cell: (b) => (b.daily_limit === null ? 'No limit' : num(b.daily_limit)) },
    { key: 'u', header: 'Used today', cell: (b) => num(b.used_today) },
    { key: 'r', header: 'Reserved now', hideOnMobile: true, cell: (b) => num(b.reserved_now ?? 0) },
    { key: 'src', header: 'Source', hideOnMobile: true, cell: (b) => titleCase(b.source ?? 'none') },
    { key: 's', header: 'State', cell: (b) => (b.daily_limit === null ? <span className="text-muted">—</span>
      : <HealthBadge state={b.exhausted ? 'bad' : 'ok'} okText="Within budget" badText="Exhausted" />) },
  ];
  return (
    <>
      {q.error ? <Card><ErrorState error={q.error} onRetry={q.reload} /></Card> : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {q.loading || !u ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />) : (
            <>
              <StatCard label="Provider calls" value={num(u.requests_total)} hint={`${num(u.requests_today)} today`} />
              <StatCard label="Success rate" value={pct(u.success_rate)} hint={`${pct(u.failure_rate)} failed`} />
              <StatCard label="Fallback rate" value={pct(u.fallback_rate)} hint={`${num(u.fallback_events)} calls served by a fallback`} />
              <StatCard label="Rate-limit events" value={num(u.rate_limit_events ?? 0)} hint={`${num(u.retries_total ?? 0)} same-model retries`} />
            </>
          )}
        </div>
      )}

      {u?.tokens ? (
        <Card className="mt-6" title="Tokens">
          <Facts items={[
            ['Reported by the provider', `${num(u.tokens.reported.total)} (${num(u.tokens.reported.calls)} calls)`],
            ['Estimated by the gateway', `${num(u.tokens.estimated.total)} (${num(u.tokens.estimated.calls)} calls)`],
            ['Calls with estimated tokens', pct(u.tokens.estimated_call_share_pct)],
            ['Cost', 'Not available'],
          ]} />
          <p className="mt-3 text-xs text-muted">{u.tokens.note}</p>
          <NotAvailable reason={u.pricing?.billing_model ?? 'No verified price is configured, so no cost is shown. Nothing here is a bill.'} />
        </Card>
      ) : null}

      <Card className="mt-6" title="By model" padded={false}>
        {q.loading && !u ? <Loading /> : rows.length === 0 ? <p className="p-5 text-sm text-muted">No calls recorded yet.</p>
          : <DataTable caption="Usage by model" columns={cols} rows={rows} rowKey={(r) => r.model} />}
      </Card>

      <Card className="mt-6" title="Daily token budgets" padded={false}>
        {budgets.loading && !budgets.data ? <Loading /> : budgets.error ? <ErrorState error={budgets.error} onRetry={budgets.reload} />
          : <DataTable caption="Daily token budgets" columns={bCols} rows={budgets.data!.budgets} rowKey={(b) => b.task} />}
        {budgets.data ? <p className="px-5 pb-4 pt-2 text-xs text-muted">{budgets.data.note} Limits are set in the mobile admin.</p> : null}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- providers & health
function ProvidersTab() {
  const providers = useApi('ai-providers', (s) => adminGet<{ providers: AiProviderGroup[] }>('ai/providers', undefined, s));
  const health = useApi('ai-health', (s) => adminGet<AiHealth>('ai/health', undefined, s));
  const pCols: Column<AiProviderGroup>[] = [
    { key: 'n', header: 'Provider', cell: (p) => <span className="font-medium text-ink">{titleCase(p.provider)}</span> },
    { key: 's', header: 'Status', cell: (p) => <HealthBadge state={!p.configured ? 'bad' : p.status === 'AVAILABLE' ? 'ok' : 'unknown'}
      okText="Available" badText="Not configured" unknownText="No call yet" /> },
    { key: 'cap', header: 'Capabilities', hideOnMobile: true, cell: (p) => p.capabilities.map(titleCase).join(', ') },
    { key: 'ep', header: 'Endpoints', hideOnMobile: true, cell: (p) => (
      <ul className="space-y-0.5 text-xs">{p.endpoints.map((e) => <li key={e.purpose}>{e.purpose}: {e.host}</li>)}</ul>
    ) },
    { key: 'm', header: 'Models', hideOnMobile: true, cell: (p) => `${p.models_active} active, ${p.models_experimental} experimental, ${p.models_retired} retired` },
    { key: 'lh', header: 'Last successful call', cell: (p) => dateTime(p.last_health_check) },
  ];
  const hCols: Column<AiHealth['models'][number]>[] = [
    { key: 'n', header: 'Model', cell: (m) => <span className="font-medium text-ink">{m.display_name}</span> },
    { key: 'st', header: 'Status', cell: (m) => <HealthBadge state={m.status === 'AVAILABLE' ? 'ok' : (m.status === 'UNAVAILABLE' || m.status === 'DEGRADED' || m.status === 'RATE_LIMITED') ? 'bad' : 'unknown'}
      okText="Available" badText={titleCase(m.status)} unknownText={titleCase(m.status)} /> },
    { key: 'ci', header: 'Circuit', cell: (m) => (m.circuit.state === 'closed' ? <Badge tone="success">Closed</Badge>
      : <Badge tone="danger">{m.circuit.state === 'open' ? `Open (${m.circuit.retry_in_s ?? '?'} s)` : 'Half-open'}</Badge>) },
    { key: 'ls', header: 'Last success', hideOnMobile: true, cell: (m) => dateTime(m.last_success) },
    { key: 'll', header: 'Last latency', hideOnMobile: true, cell: (m) => ms(m.last_latency_ms) },
    { key: 'f', header: 'Failures', hideOnMobile: true, cell: (m) => num(m.failure_count) },
  ];
  return (
    <>
      <Card title="AI providers" padded={false}>
        {providers.loading && !providers.data ? <Loading /> : providers.error ? <ErrorState error={providers.error} onRetry={providers.reload} />
          : <DataTable caption="AI providers" columns={pCols} rows={providers.data!.providers} rowKey={(p) => p.provider} />}
        <p className="px-5 pb-4 pt-2 text-xs text-muted">
          Credentials are server-side settings and are never shown. &quot;Available&quot; means a real call succeeded; Vocabist never reports a
          status it has not observed.
        </p>
      </Card>
      <Card className="mt-6" title="Model health and circuit breaker" padded={false}>
        {health.loading && !health.data ? <Loading /> : health.error ? <ErrorState error={health.error} onRetry={health.reload} /> : (
          <>
            <DataTable caption="Model health" columns={hCols} rows={health.data!.models} rowKey={(m) => m.model} />
            <p className="px-5 pb-4 pt-2 text-xs text-muted">
              {health.data!.breaker.enabled
                ? `A model is skipped for ${health.data!.breaker.cooldown_s} s after ${health.data!.breaker.threshold} consecutive timeouts, connection errors or provider errors. Rate limits and malformed output do not open a circuit.`
                : 'The circuit breaker is switched off.'}
            </p>
          </>
        )}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- benchmark
type BenchRow = AiBenchmarkModel & { id: string };

function BenchmarkTab() {
  const q = useApi('ai-benchmark', (s) => adminGet<AiBenchmark>('ai/benchmark', undefined, s));
  const d = q.data;
  const rows: BenchRow[] = d ? Object.entries(d.models)
    .map(([id, m]) => ({ id, ...m }))
    .filter((r) => r.headline && r.headline.value !== null)
    .sort((a, b) => (a.kind ?? '').localeCompare(b.kind ?? '') || (b.headline?.value ?? 0) - (a.headline?.value ?? 0)) : [];
  const cols: Column<BenchRow>[] = [
    { key: 'm', header: 'Model', cell: (r) => <div><p className="font-medium text-ink">{r.label ?? r.id}</p><p className="text-xs text-muted">{r.id}</p></div> },
    { key: 'k', header: 'Workload', cell: (r) => titleCase(r.kind) },
    { key: 'h', header: 'Result', cell: (r) => (
      <div>
        <p className="font-medium text-ink tabular-nums">{r.headline?.value}</p>
        <p className="text-xs text-muted">{r.headline ? `${metricLabel(r.headline.metric)} (${r.headline.scale})` : ''}</p>
        <p className="text-xs text-muted">{r.headline?.basis}</p>
      </div>
    ) },
    { key: 'l', header: 'Latency (median)', hideOnMobile: true, cell: (r) => ms(r.latency_ms?.median) },
    { key: 'a', header: 'Endpoint', hideOnMobile: true, cell: (r) => titleCase(r.availability?.status) },
  ];
  return (
    <Card title="Latest completed benchmark" padded={false}>
      {q.loading && !d ? <Loading /> : q.error ? <ErrorState error={q.error} onRetry={q.reload} /> : (
        <>
          <div className="p-5">
            <Facts items={[
              ['Run', d!.run.main_run ? <a className="text-brand underline" href={d!.run.main_run.url} rel="noreferrer noopener" target="_blank">{d!.run.main_run.id}</a> : '—'],
              ['Date', dateOnly(d!.run.main_run?.date)],
              ['Provider calls', num(d!.run.main_run?.calls)],
              ['Commit', d!.run.main_run?.commit.slice(0, 7) ?? '—'],
            ]} />
          </div>
          <DataTable caption="Benchmark results" columns={cols} rows={rows} rowKey={(r) => r.id} />
          <ul className="list-disc space-y-1 px-9 pb-4 pt-2 text-xs text-muted">
            {d!.run.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        </>
      )}
    </Card>
  );
}

// --------------------------------------------------------------------------- settings audit
type SettingsAudit = { key: string; action: string; actor: string; changed_at: string; old_version?: number | null; new_version?: number | null;
  reason?: string | null };
function AuditTab() {
  const a = useApi('ai-settings-audit', (s) => adminGet<{ audit: SettingsAudit[] }>('ai/settings/audit', { limit: 200 }, s));
  return (
    <Card title="AI settings history" padded={false}>
      {a.loading && !a.data ? <div className="p-5"><Skeleton className="h-40" /></div> : a.error ? <ErrorState error={a.error} onRetry={a.reload} />
        : a.data?.audit.length ? (
          <div className="p-5"><Timeline entries={a.data.audit.map((x) => ({ at: x.changed_at, action: `${x.key} · ${x.action}`, actor: x.actor,
            reason: x.reason, subject: x.new_version ? `v${x.old_version ?? 0} → v${x.new_version}` : null }))} /></div>)
        : <EmptyState title="No recorded AI setting changes" description="History exists only where the AI settings are stored in the database (migration 029)." />}
    </Card>
  );
}

// --------------------------------------------------------------------------- Raman (aggregate counts only)
function RamanTab() {
  type Count = number | string;
  const r = useApi('raman-metrics', (s) => adminGet<{ feedback: Record<string, Count>;
    conversations?: { total: Count; by_mode: Record<string, Count>; learners: Count }; suppression?: string; scope: string;
    privacy: string; turn_metrics: { available: boolean; reason: string } }>('raman/metrics', undefined, s));
  const show = (v: Count) => (v === 'withheld' ? 'Withheld' : String(v));
  return (
    <Card title="Raman (aggregate counts only)">
      {r.loading && !r.data ? <Skeleton className="h-24" /> : r.error ? <ErrorState error={r.error} onRetry={r.reload} /> : r.data ? (
        <div className="space-y-4 text-sm">
          <div className="grid gap-4 sm:grid-cols-3">
            {(['total', 'helpful', 'not_helpful'] as const).map((k) => <StatCard key={k} label={`Feedback · ${titleCase(k)}`} value={show(r.data!.feedback[k] ?? 0)} />)}
          </div>
          {r.data.conversations ? (
            <div className="grid gap-4 sm:grid-cols-3">
              <StatCard label="Conversations" value={show(r.data.conversations.total)} />
              <StatCard label="Learners using Raman" value={show(r.data.conversations.learners)} />
              <div className="rounded-xl border border-border p-4">
                <p className="text-xs font-medium text-muted">Conversations by mode</p>
                <ul className="mt-2 space-y-0.5 text-xs">{Object.entries(r.data.conversations.by_mode).map(([m, v]) => (
                  <li key={m} className="flex justify-between"><span>{titleCase(m)}</span><span className="tabular-nums">{show(v)}</span></li>))}</ul>
              </div>
            </div>) : null}
          <p className="text-xs text-muted">{r.data.scope} {r.data.suppression ?? 'Counts below 10 are shown as “<10”.'}</p>
          <p className="text-xs text-muted">{r.data.privacy}</p>
          <p className="text-xs text-muted">{r.data.turn_metrics.reason}</p>
        </div>) : null}
    </Card>
  );
}

// --------------------------------------------------------------------------- page
export default function AiPlatformPage() {
  const [tab, setTab] = useState<Tab>('models');
  return (
    <>
      <PageHeader title="AI platform" crumbs={[{ label: 'Overview', href: '/' }, { label: 'AI platform' }]}
        description="Models, routing, usage, health, settings history and aggregate Raman figures. Nemotron Lightning and Bolt are protected: disabling, removing or demoting them needs the ai.protected permission, re-authentication, a reason and a safe fallback." />
      <Tabs<Tab> label="AI platform sections" tabs={TABS} value={tab} onChange={setTab} />
      {tab === 'models' ? <ModelsTab /> : null}
      {tab === 'routing' ? <RoutingTab /> : null}
      {tab === 'usage' ? <UsageTab /> : null}
      {tab === 'providers' ? <ProvidersTab /> : null}
      {tab === 'health' ? <ModelHealthTab /> : null}
      {tab === 'benchmark' ? <BenchmarkTab /> : null}
      {tab === 'audit' ? <AuditTab /> : null}
      {tab === 'raman' ? <RamanTab /> : null}
    </>
  );
}
