'use client';

import { useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Card, Select, Skeleton } from '@/components/ui/primitives';
import { DataTable, PageHeader, StatCard, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState } from '@/components/ui/states';
import { useApi } from '@/hooks/useApi';
import { adminGet } from '@/lib/client/api';
import { num, pct, titleCase } from '@/lib/client/format';
import { toSeries } from '@/lib/client/charts';
import type { Dashboard, Insights, UsageAgg } from '@/types/api';
import type { Metrics } from '@/types/admin2';
import { Async, RangePicker, SeriesChart, rangeQuery } from '@/components/admin2/common';

const tooltip = { background: 'rgb(var(--surface-2))', border: '1px solid rgb(var(--border))', borderRadius: 12, color: 'rgb(var(--ink))' };
const COLORS = ['rgb(var(--brand))', 'rgb(var(--accent))', 'rgb(var(--muted))', 'rgb(var(--success))', 'rgb(var(--border-strong))'];

function HBar({ data, label }: { data: { name: string; value: number }[]; label: string }) {
  if (!data.length) return <EmptyState title="No requests recorded" />;
  return (
    <div style={{ height: Math.max(160, data.length * 34) }} role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ left: 8, right: 16 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--border))" horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={{ fill: 'rgb(var(--muted))', fontSize: 12 }} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey="name" width={150} tick={{ fill: 'rgb(var(--ink-2))', fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tooltip} />
          <Bar dataKey="value" name="Requests" fill="rgb(var(--brand))" radius={[0, 4, 4, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function AnalyticsPage() {
  const [days, setDays] = useState(30);
  const usage = useApi('usage', (s) => adminGet<UsageAgg>('ai/usage', undefined, s));
  const insights = useApi(`insights:${days}`, (s) => adminGet<Insights>('ai/insights', { days }, s));
  const dash = useApi('dashboard', (s) => adminGet<Dashboard>('dashboard', undefined, s));
  const [learnDays, setLearnDays] = useState(30);
  const lq = rangeQuery(learnDays);
  const learning = useApi(`learning:${lq.from}:${lq.to}`, (s) => adminGet<Metrics>('metrics', lq, s));
  const u = usage.data;
  const v = dash.data?.vocabulary;
  const vocabPie = v ? toSeries({ Published: v.published, 'Pending review': v.review, Draft: v.draft, Archived: v.archived }).filter((x) => x.value > 0) : [];

  type M = Insights['models'][number];
  const cols: Column<M>[] = [
    { key: 'model', header: 'Model', cell: (m) => <span className="font-medium text-ink">{m.model}</span> },
    { key: 'provider', header: 'Provider', hideOnMobile: true, cell: (m) => titleCase(m.provider) },
    { key: 'req', header: 'Requests', cell: (m) => num(m.requests) },
    { key: 'ok', header: 'Success', cell: (m) => pct(m.success_rate) },
    { key: 'lat', header: 'Avg latency', hideOnMobile: true, cell: (m) => (m.avg_latency_ms == null ? '—' : `${num(m.avg_latency_ms)} ms`) },
  ];

  return (
    <>
      <PageHeader title="Analytics" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Analytics' }]}
        description="Only figures the backend records. Nothing is estimated or extrapolated. Learning figures are aggregates across all accounts." />

      <h2 className="mb-3 font-display text-2xl font-semibold">AI usage</h2>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {usage.loading ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />) : usage.error ? null : (
          <>
            <StatCard label="Requests (all time)" value={num(u?.requests_total)} hint={`${num(u?.requests_week)} this week · ${num(u?.requests_today)} today`} />
            <StatCard label="Success rate" value={pct(u?.success_rate)} hint={`${num(u?.failure)} failed`} />
            <StatCard label="Fallbacks" value={pct(u?.fallback_rate)} hint={`${num(u?.fallback_events)} fallback events`} />
            <StatCard label="Average latency" value={u?.avg_latency_ms == null ? '—' : `${num(u.avg_latency_ms)} ms`}
              hint={u?.total_tokens == null ? (u?.token_info || 'Token counts not recorded') : `${num(u.total_tokens)} tokens`} />
          </>
        )}
      </div>
      {usage.error ? <Card className="mt-4"><ErrorState error={usage.error} onRetry={usage.reload} /></Card> : null}
      {u ? (
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <Card title="Requests by task"><HBar data={toSeries(u.by_task, titleCase)} label="Requests by task" /></Card>
          <Card title="Requests by model"><HBar data={toSeries(u.by_model)} label="Requests by model" /></Card>
        </div>
      ) : null}

      <Card className="mt-6" title="Model performance" padded={false}
        actions={<Select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="h-8 w-32 text-xs">
          <option value={7}>7 days</option><option value={30}>30 days</option><option value={90}>90 days</option></Select>}>
        {insights.loading && !insights.data ? <div className="p-5"><Skeleton className="h-40" /></div> : insights.error ? (
          <ErrorState error={insights.error} onRetry={insights.reload} />
        ) : insights.data?.models.length ? (
          <>
            <p className="px-5 pt-4 text-sm text-muted">
              {num(insights.data.total_requests)} requests in {insights.data.period_days} days · {pct(insights.data.overall_success_rate)} success
              {insights.data.overall_avg_latency_ms != null ? ` · ${num(insights.data.overall_avg_latency_ms)} ms average` : ''}
            </p>
            <DataTable caption="Model performance" columns={cols} rows={insights.data.models} rowKey={(m) => `${m.provider}:${m.model}`} />
          </>
        ) : <EmptyState title="No AI requests in this period" />}
      </Card>

      <h2 className="mb-3 mt-8 font-display text-2xl font-semibold">Content</h2>
      <Card title="Vocabulary by status">
        {dash.loading ? <Skeleton className="h-56" /> : dash.error ? <ErrorState error={dash.error} onRetry={dash.reload} /> : vocabPie.length ? (
          <div className="grid items-center gap-4 md:grid-cols-2">
            <div className="h-56" role="img" aria-label="Pie chart of vocabulary by status">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={vocabPie} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2}>
                    {vocabPie.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Tooltip contentStyle={tooltip} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <ul className="space-y-2 text-sm">
              {vocabPie.map((x, i) => (
                <li key={x.name} className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2"><span className="h-3 w-3 rounded-sm" style={{ background: COLORS[i % COLORS.length] }} aria-hidden />{x.name}</span>
                  <span className="tabular-nums">{num(x.value)}</span>
                </li>
              ))}
              <li className="flex justify-between border-t border-border pt-2 text-muted"><span>AI-generated (all statuses)</span><span>{num(v?.ai_generated)}</span></li>
            </ul>
          </div>
        ) : <EmptyState title="No vocabulary yet" />}
      </Card>

      <h2 className="mb-3 mt-8 font-display text-2xl font-semibold">Learning and engagement</h2>
      <div className="mb-3 flex justify-end"><RangePicker value={learnDays} onChange={setLearnDays} id="learn-range" /></div>
      <Async state={learning} skeleton="h-72">
        {(m) => (
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Active learners per day"><SeriesChart data={m.daily} label="Active learners per day" series={[{ key: 'active_users', label: 'Active learners' }]} /></Card>
            <Card title="Answers per day"><SeriesChart data={m.daily} label="Answers per day"
              series={[{ key: 'new_word_answers', label: 'New words' }, { key: 'review_answers', label: 'Reviews' }, { key: 'correct_answers', label: 'Correct' }]} /></Card>
            <Card title="Registrations per day"><SeriesChart data={m.daily} label="Registrations per day" series={[{ key: 'registrations', label: 'New accounts' }]} /></Card>
            <Card title="Summary">
              <ul className="space-y-2 text-sm">
                <li className="flex justify-between"><span>Daily / weekly / monthly active</span><span className="tabular-nums">{num(m.active_users.dau)} / {num(m.active_users.wau)} / {num(m.active_users.mau)}</span></li>
                <li className="flex justify-between"><span>Words in progress</span><span className="tabular-nums">{num(m.vocabulary_progress.words_in_progress)}</span></li>
                <li className="flex justify-between"><span>Words mastered (in range)</span><span className="tabular-nums">{num(m.vocabulary_progress.words_mastered)} ({num(m.vocabulary_progress.mastered_in_range)})</span></li>
                <li className="flex justify-between"><span>Game sessions</span><span className="tabular-nums">{m.games.available === false ? 'Not available' : num(m.games.sessions)}</span></li>
              </ul>
              <p className="mt-3 text-xs text-muted">Active = {m.active_users.definition}. An answer on a word the learner had seen before counts as a review. Days are UTC.</p>
            </Card>
          </div>
        )}
      </Async>
    </>
  );
}
