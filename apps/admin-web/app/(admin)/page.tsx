'use client';

import Link from 'next/link';
import { Activity, BookOpen, Bot, MessagesSquare, Split, Users } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Card, HealthBadge, Skeleton } from '@/components/ui/primitives';
import { PageHeader, StatCard } from '@/components/ui/data';
import { ErrorState, NotAvailable } from '@/components/ui/states';
import { useApi } from '@/hooks/useApi';
import { adminGet, request } from '@/lib/client/api';
import { num, pct } from '@/lib/client/format';
import { countByStatus } from '@/lib/client/content';
import type { AdminComparison, AdminScenario, Dashboard, Health } from '@/types/api';

const MISSING_USERS = 'The backend has no endpoint for user counts, registrations or active users (see docs/ADMIN_WEB_ARCHITECTURE.md, "Missing backend capabilities").';

export default function Overview() {
  const dash = useApi('dashboard', (s) => adminGet<Dashboard>('dashboard', undefined, s));
  const scen = useApi('scenarios', (s) => adminGet<{ scenarios: AdminScenario[]; total: number }>('scenarios', undefined, s));
  const comp = useApi('comparisons', (s) => adminGet<{ comparisons: AdminComparison[]; total: number }>('comparisons', undefined, s));
  const health = useApi('health', (s) => request<Health>('/api/health', { signal: s }));

  const v = dash.data?.vocabulary;
  const sc = countByStatus(scen.data?.scenarios ?? []);
  const cc = countByStatus(comp.data?.comparisons ?? []);
  const chart = v ? [
    { name: 'Published', Vocabulary: v.published, Situations: sc.PUBLISHED ?? 0, Comparisons: cc.PUBLISHED ?? 0 },
    { name: 'Pending review', Vocabulary: v.review, Situations: sc.REVIEW ?? 0, Comparisons: cc.REVIEW ?? 0 },
    { name: 'Draft', Vocabulary: v.draft, Situations: sc.DRAFT ?? 0, Comparisons: cc.DRAFT ?? 0 },
    { name: 'Archived', Vocabulary: v.archived, Situations: sc.ARCHIVED ?? 0, Comparisons: cc.ARCHIVED ?? 0 },
  ] : [];

  return (
    <>
      <PageHeader title="Overview" description="Live figures from the Vocabist backend. Metrics the backend does not provide are marked as not available." />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {dash.loading ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />) : dash.error ? null : (
          <>
            <StatCard label="Vocabulary" icon={<BookOpen className="h-5 w-5" aria-hidden />} value={num(v?.total)}
              hint={`${num(v?.published)} published · ${num(v?.review)} pending review`} />
            <StatCard label="Real-world situations" icon={<MessagesSquare className="h-5 w-5" aria-hidden />}
              value={scen.error ? '—' : num(scen.data?.total)} hint={scen.error ? scen.error.message : `${num(sc.PUBLISHED ?? 0)} published · ${num(sc.REVIEW ?? 0)} pending review`} />
            <StatCard label="Confused-word sets" icon={<Split className="h-5 w-5" aria-hidden />}
              value={comp.error ? '—' : num(comp.data?.total)} hint={comp.error ? comp.error.message : `${num(cc.PUBLISHED ?? 0)} published · ${num(cc.REVIEW ?? 0)} pending review`} />
            <StatCard label="AI requests today" tone="accent" icon={<Bot className="h-5 w-5" aria-hidden />} value={num(dash.data?.ai.requests_today)}
              hint={`${pct(dash.data?.ai.success_rate)} success · ${num(dash.data?.ai.requests_week)} this week`} />
          </>
        )}
      </div>
      {dash.error ? <Card className="mt-4"><ErrorState error={dash.error} onRetry={dash.reload} /></Card> : null}

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Content by status" className="lg:col-span-2">
          {dash.loading ? <Skeleton className="h-64" /> : chart.length ? (
            <div className="h-64" role="img" aria-label="Bar chart of vocabulary, situations and comparisons by status">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chart} margin={{ left: -10, right: 8, top: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--border))" vertical={false} />
                  <XAxis dataKey="name" tick={{ fill: 'rgb(var(--muted))', fontSize: 12 }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fill: 'rgb(var(--muted))', fontSize: 12 }} axisLine={false} tickLine={false} allowDecimals={false} />
                  <Tooltip contentStyle={{ background: 'rgb(var(--surface-2))', border: '1px solid rgb(var(--border))', borderRadius: 12, color: 'rgb(var(--ink))' }} />
                  <Bar dataKey="Vocabulary" fill="rgb(var(--brand))" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Situations" fill="rgb(var(--accent))" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Comparisons" fill="rgb(var(--muted))" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : <NotAvailable reason="Content counts could not be loaded." />}
        </Card>

        <Card title="Platform status" actions={<Link href="/health" className="text-xs text-brand hover:underline">Details</Link>}>
          {health.loading ? <Skeleton className="h-40" /> : health.error ? <ErrorState error={health.error} onRetry={health.reload} /> : (
            <ul className="space-y-3 text-sm">
              <StatusRow label="API (liveness)" ok={!!health.data?.liveness.ok} extra={health.data?.liveness.latency_ms != null ? `${health.data.liveness.latency_ms} ms` : undefined} />
              <StatusRow label="API (readiness)" ok={!!health.data?.readiness.ok} />
              <StatusRow label="Database" ok={health.data?.readiness.database === true} unknown={health.data?.readiness.database === null} />
              <StatusRow label="NVIDIA AI key" ok={dash.data?.nvidia_configured === true} unknown={!dash.data} />
              <StatusRow label="AI jobs failed (last 100)" ok={(dash.data?.jobs.failed ?? 0) === 0} unknown={!dash.data} extra={num(dash.data?.jobs.failed)} />
            </ul>
          )}
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title={<span className="flex items-center gap-2"><Users className="h-4 w-4" aria-hidden />Users and engagement</span>}>
          <div className="space-y-3">
            {['Registered users', 'New registrations', 'Daily active users', 'Monthly active users', 'Active learners'].map((m) => (
              <div key={m} className="flex flex-col gap-1 border-b border-border pb-3 last:border-0 last:pb-0">
                <span className="text-sm font-medium text-ink">{m}</span>
                <NotAvailable reason={MISSING_USERS} />
              </div>
            ))}
          </div>
        </Card>
        <Card title={<span className="flex items-center gap-2"><Activity className="h-4 w-4" aria-hidden />Review queue</span>}>
          <ul className="divide-y divide-border text-sm">
            <QueueRow href="/vocabulary" label="Vocabulary pending review" n={v?.review} />
            <QueueRow href="/situations?status=REVIEW" label="Situations pending review" n={scen.data ? sc.REVIEW ?? 0 : undefined} />
            <QueueRow href="/comparisons?status=REVIEW" label="Confused-word sets pending review" n={comp.data ? cc.REVIEW ?? 0 : undefined} />
            <QueueRow href="/vocabulary" label="AI-generated vocabulary (all statuses)" n={v?.ai_generated} />
          </ul>
          <p className="mt-3 text-xs text-muted">Nothing is published automatically: each item needs an editor&apos;s review and a Publish action.</p>
        </Card>
      </div>
    </>
  );
}

function StatusRow({ label, ok, unknown, extra }: { label: string; ok: boolean; unknown?: boolean; extra?: string }) {
  return (
    <li className="flex items-center justify-between gap-3">
      <span className="text-ink-2">{label}</span>
      <span className="flex items-center gap-2">
        {extra ? <span className="tabular-nums text-muted">{extra}</span> : null}
        <HealthBadge state={unknown ? 'unknown' : ok ? 'ok' : 'bad'} />
      </span>
    </li>
  );
}

function QueueRow({ href, label, n }: { href: string; label: string; n: number | undefined }) {
  return (
    <li>
      <Link href={href} className="flex items-center justify-between py-2.5 hover:text-brand">
        <span>{label}</span><span className="tabular-nums font-medium">{n === undefined ? '—' : num(n)}</span>
      </Link>
    </li>
  );
}
