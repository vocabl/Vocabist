'use client';

import Link from 'next/link';
import { useState } from 'react';
import { Activity, AlertTriangle, BookOpen, Bot, Gamepad2, UserPlus, Users } from 'lucide-react';
import { Card, HealthBadge, Skeleton } from '@/components/ui/primitives';
import { DataTable, PageHeader, StatCard, type Column } from '@/components/ui/data';
import { ErrorState, NotAvailable } from '@/components/ui/states';
import { Async, RangePicker, SeriesChart, rangeQuery } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { adminGet, request } from '@/lib/client/api';
import { dateOnly, num, pct, titleCase } from '@/lib/client/format';
import type { Dashboard, Health } from '@/types/api';
import type { Metrics } from '@/types/admin2';

type Retention = Metrics['retention'][number];

function NeedsAttention({ m, dash, health }: { m: Metrics | null; dash: Dashboard | null; health: Health | null }) {
  const items: { text: string; href?: string }[] = [];
  const failed = (m?.generation_jobs?.FAILED ?? 0) + (m?.generation_jobs?.PARTIAL ?? 0);
  if (failed) items.push({ text: `${failed} generation job(s) failed or stopped part-way in this range`, href: '/jobs' });
  if (dash?.jobs?.failed) items.push({ text: `${dash.jobs.failed} of the last 100 generation jobs failed`, href: '/jobs' });
  const unavailable = (dash?.providers ?? []).filter((p) => p.status === 'UNAVAILABLE');
  if (unavailable.length) items.push({ text: `${unavailable.length} AI model(s) unavailable: ${unavailable.map((p) => p.display_name).join(', ')}`, href: '/ai' });
  if (health && !health.readiness.ok) items.push({ text: 'The API readiness check is failing', href: '/health' });
  if (dash && dash.vocabulary.review) items.push({ text: `${num(dash.vocabulary.review)} words awaiting review`, href: '/vocabulary' });
  if (!items.length) return null;
  return (
    <Card title={<span className="flex items-center gap-2"><AlertTriangle className="h-4 w-4 text-warning" aria-hidden />Needs attention</span>} className="mb-6">
      <ul className="divide-y divide-border">
        {items.map((i) => (
          <li key={i.text} className="flex items-center justify-between gap-3 py-2 text-sm">
            <span className="text-ink">{i.text}</span>
            {i.href ? <Link href={i.href} className="shrink-0 text-brand hover:underline">Open</Link> : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function Overview() {
  const { can } = useAdmin();
  const [days, setDays] = useState(30);
  const q = rangeQuery(days);
  const metrics = useApi(`metrics:${q.from}:${q.to}`, (s) => adminGet<Metrics>('metrics', q, s));
  const dash = useApi(can('content.read') || can('ai.read') ? 'dashboard' : null, (s) => adminGet<Dashboard>('dashboard', undefined, s));
  const health = useApi('health', (s) => request<Health>('/api/health', { signal: s }));
  const m = metrics.data;

  const retCols: Column<Retention>[] = [
    { key: 'w', header: 'Cohort (week of sign-up)', cell: (r) => dateOnly(r.cohort_week) },
    { key: 's', header: 'Accounts', cell: (r) => num(r.size) },
    { key: 'r1', header: 'Active in week 2', cell: (r) => (r.size ? pct((100 * r.returned_week_1) / r.size) : '—') },
    { key: 'r4', header: 'Active in week 5', cell: (r) => (r.size ? pct((100 * r.returned_week_4) / r.size) : '—') },
  ];

  return (
    <>
      <PageHeader title="Overview" description="Live aggregate figures from the Vocabist database. Nothing is estimated; days are UTC."
        actions={<RangePicker value={days} onChange={setDays} />} />

      <NeedsAttention m={m} dash={dash.data} health={health.data} />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.loading && !m ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />) : m ? (
          <>
            <StatCard label="Registered accounts" icon={<Users className="h-5 w-5" aria-hidden />} value={num(m.users_total)}
              hint={`${num(m.registrations_in_range)} new in range`} />
            <StatCard label="Daily active" icon={<Activity className="h-5 w-5" aria-hidden />} value={num(m.active_users.dau)}
              hint={`${num(m.active_users.wau)} weekly · ${num(m.active_users.mau)} monthly`} />
            <StatCard label="Words mastered" icon={<BookOpen className="h-5 w-5" aria-hidden />} value={num(m.vocabulary_progress.words_mastered)}
              hint={`${num(m.vocabulary_progress.mastered_in_range)} in range · ${num(m.vocabulary_progress.reviews_due_now)} reviews due now`} />
            <StatCard label="Game sessions" tone="accent" icon={<Gamepad2 className="h-5 w-5" aria-hidden />}
              value={m.games.available === false ? '—' : num(m.games.sessions)}
              hint={m.games.available === false ? 'Games tables not available (migration 037)' : `${num(m.games.players)} players · ${num(m.games.completed)} completed`} />
          </>
        ) : null}
      </div>
      {metrics.error ? <Card className="mt-4"><ErrorState error={metrics.error} onRetry={metrics.reload} title="Platform figures are unavailable" /></Card> : null}
      {m ? <p className="mt-2 text-xs text-muted">Active = {m.active_users.definition}.</p> : null}

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card title="Learning activity" className="xl:col-span-2">
          <Async state={metrics} skeleton="h-64">
            {(d) => <SeriesChart data={d.daily} label="Daily learning activity"
              series={[{ key: 'answers', label: 'Answers' }, { key: 'review_answers', label: 'Review answers' },
                { key: 'active_users', label: 'Active learners' }]} />}
          </Async>
        </Card>
        <Card title="Registrations">
          <Async state={metrics} skeleton="h-64">
            {(d) => <SeriesChart data={d.daily} label="New registrations per day" series={[{ key: 'registrations', label: 'New accounts' }]} />}
          </Async>
        </Card>
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card title="Retention by sign-up week" className="xl:col-span-2" padded={false}>
          <Async state={metrics} empty={(d) => !d.retention.length}>
            {(d) => <DataTable caption="Retention by cohort" columns={retCols} rows={d.retention} rowKey={(r) => r.cohort_week} />}
          </Async>
        </Card>
        <Card title="Content pipeline">
          <Async state={metrics}>
            {(d) => (
              <ul className="space-y-2 text-sm">
                {Object.entries(d.content_status).map(([k, v]) => (
                  <li key={k} className="flex justify-between"><span className="text-ink-2">Words · {titleCase(k)}</span><span className="tabular-nums">{num(v)}</span></li>
                ))}
                {d.generation_jobs.available === false ? <li className="text-xs text-muted">Generation job history is not available (migration 027).</li>
                  : Object.entries(d.generation_jobs).map(([k, v]) => (
                    <li key={k} className="flex justify-between"><span className="text-ink-2">Generation jobs · {titleCase(k)}</span><span className="tabular-nums">{num(v as number)}</span></li>
                  ))}
                {can('content.read') ? <li><Link className="text-brand hover:underline" href="/vocabulary">Open the review queue</Link></li> : null}
              </ul>
            )}
          </Async>
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title={<span className="flex items-center gap-2"><Bot className="h-4 w-4" aria-hidden />AI today</span>}>
          {!can('ai.read') ? <NotAvailable reason="Your role does not include AI information." /> : (
            <Async state={dash}>
              {(d) => (
                <div className="space-y-3 text-sm">
                  <p className="text-ink-2">{num(d.ai.requests_today)} requests today · {pct(d.ai.success_rate)} success · {pct(d.ai.fallback_rate)} fallbacks</p>
                  <ul className="divide-y divide-border">
                    {d.providers.filter((p) => p.lifecycle !== 'retired').slice(0, 8).map((p) => (
                      <li key={p.key} className="flex items-center justify-between py-1.5">
                        <span>{p.display_name}</span>
                        <HealthBadge state={p.status === 'AVAILABLE' ? 'ok' : p.status === 'UNAVAILABLE' ? 'bad' : 'unknown'}
                          okText="Available" badText="Unavailable" />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Async>
          )}
        </Card>
        <Card title={<span className="flex items-center gap-2"><UserPlus className="h-4 w-4" aria-hidden />System health</span>}>
          <Async state={health}>
            {(h) => (
              <ul className="space-y-2 text-sm">
                <li className="flex justify-between"><span>API liveness</span><HealthBadge state={h.liveness.ok ? 'ok' : 'bad'} /></li>
                <li className="flex justify-between"><span>API readiness</span><HealthBadge state={h.readiness.ok ? 'ok' : 'bad'} /></li>
                <li className="flex justify-between"><span>Database</span><HealthBadge state={h.readiness.database === null ? 'unknown' : h.readiness.database ? 'ok' : 'bad'} /></li>
                <li className="flex justify-between"><span>NVIDIA configured</span><HealthBadge state={h.readiness.nvidia_configured === null ? 'unknown' : h.readiness.nvidia_configured ? 'ok' : 'bad'} okText="Yes" badText="No" /></li>
              </ul>
            )}
          </Async>
        </Card>
      </div>
    </>
  );
}
