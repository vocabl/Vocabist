'use client';

import { useState } from 'react';
import { History, RotateCw } from 'lucide-react';
import { Badge, Button, Card, Select, Skeleton } from '@/components/ui/primitives';
import { DataTable, type Column } from '@/components/ui/data';
import { ErrorState } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, ms, num, titleCase } from '@/lib/client/format';
import { intervalLabel, statusText, statusTone } from '@/lib/client/health';
import type { MonitorHistoryItem, MonitorOverview, MonitorRow } from '@/types/api';

function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{statusText(status)}</Badge>;
}

function HistoryPanel({ model, onClose }: { model: string; onClose: () => void }) {
  const q = useApi(`ai-monitor-history-${model}`, (s) => adminGet<{ history: MonitorHistoryItem[] }>('ai/monitor/history', { model, limit: 30 }, s));
  const cols: Column<MonitorHistoryItem>[] = [
    { key: 'ts', header: 'Checked (UTC)', cell: (h) => dateTime(h.ts) },
    { key: 'st', header: 'Status', cell: (h) => (h.skipped ? <Badge tone="neutral">Skipped: budget</Badge> : <StatusBadge status={h.status ?? 'UNKNOWN'} />) },
    { key: 'lat', header: 'Latency', hideOnMobile: true, cell: (h) => ms(h.latency_ms) },
    { key: 'http', header: 'HTTP', hideOnMobile: true, cell: (h) => h.http_status ?? '—' },
    { key: 'err', header: 'Error', cell: (h) => <span className="text-xs">{h.error || '—'}</span> },
    { key: 'src', header: 'Source', hideOnMobile: true, cell: (h) => titleCase(h.source) },
    { key: 'tok', header: 'Tokens', hideOnMobile: true, cell: (h) => `${num(h.tokens_total)}${h.tokens_estimated ? ' (est.)' : ''}` },
  ];
  return (
    <Card className="mt-4" title={`History: ${model}`} padded={false}
      actions={<Button size="sm" variant="ghost" onClick={onClose}>Close</Button>}>
      {q.loading && !q.data ? <div className="p-5"><Skeleton className="h-24" /></div> : q.error ? <ErrorState error={q.error} onRetry={q.reload} />
        : q.data!.history.length === 0 ? <p className="p-5 text-sm text-muted">No checks recorded yet.</p>
          : <DataTable caption={`Health history for ${model}`} columns={cols} rows={q.data!.history} rowKey={(h) => `${h.ts}-${h.source}`} />}
    </Card>
  );
}

export default function ModelHealthTab() {
  const q = useApi('ai-monitor', (s) => adminGet<MonitorOverview>('ai/monitor', undefined, s));
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [history, setHistory] = useState<string | null>(null);

  const fail = (e: unknown) => {
    toast.show(e instanceof ApiError ? e.message : 'The request failed.', 'error');
    if (e instanceof ApiError && e.status === 409) q.reload();          // changed meanwhile: show the saved values
  };
  const checkNow = async (key: string) => {
    setBusy(key);
    try {
      await adminSend('POST', `ai/monitor/${encodeURIComponent(key)}/check`);
      q.reload();
    } catch (e) { fail(e); } finally { setBusy(null); }
  };
  const update = async (path: string, body: unknown, key: string) => {
    setBusy(key);
    try {
      await adminSend('PUT', path, body);
      q.reload();
    } catch (e) { fail(e); } finally { setBusy(null); }
  };

  const cols: Column<MonitorRow>[] = [
    { key: 'name', header: 'Model', cell: (m) => (
      <div><p className="font-medium text-ink">{m.display_name}</p><p className="text-xs text-muted">{m.provider}</p></div>
    ) },
    { key: 'status', header: 'Status', cell: (m) => (
      <div className="space-y-1">
        <StatusBadge status={m.status} />
        {m.paused_reason ? <p className="text-xs text-muted">Paused: {m.paused_reason}</p> : null}
        {m.checking ? <p className="text-xs text-muted">Checking…</p> : null}
      </div>
    ) },
    { key: 'checked', header: 'Last checked', hideOnMobile: true, cell: (m) => dateTime(m.last_checked) },
    { key: 'lat', header: 'Latency', hideOnMobile: true, cell: (m) => ms(m.latency_ms) },
    { key: 'fails', header: 'Failures in a row', hideOnMobile: true, cell: (m) => num(m.consecutive_failures) },
    { key: 'err', header: 'Last error', hideOnMobile: true, cell: (m) => (m.error ? <span className="text-xs">{m.error}</span> : '—') },
    { key: 'ok', header: 'Last success', hideOnMobile: true, cell: (m) => dateTime(m.last_success) },
    { key: 'mon', header: 'Monitoring', cell: (m) => (
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-1.5 text-xs">
          <input type="checkbox" checked={m.monitoring_enabled} disabled={busy === m.model}
            aria-label={`Monitor ${m.display_name}`}
            onChange={(e) => update(`ai/monitor/${encodeURIComponent(m.model)}`, { enabled: e.target.checked }, m.model)} />
          On
        </label>
        <Select aria-label={`Interval for ${m.display_name}`} value={m.interval_s} className="h-8 w-24 text-xs" disabled={busy === m.model}
          onChange={(e) => update(`ai/monitor/${encodeURIComponent(m.model)}`, { interval_s: Number(e.target.value) }, m.model)}>
          {(q.data?.settings.intervals ?? [30, 60, 300]).map((i) => <option key={i} value={i}>{intervalLabel(i)}</option>)}
        </Select>
      </div>
    ) },
    { key: 'act', header: '', cell: (m) => (
      <div className="flex gap-2">
        <Button size="sm" variant="secondary" loading={busy === m.model} icon={<RotateCw className="h-3.5 w-3.5" aria-hidden />}
          aria-label={`Check ${m.display_name} now`} onClick={() => checkNow(m.model)}>Check now</Button>
        <Button size="sm" variant="ghost" icon={<History className="h-3.5 w-3.5" aria-hidden />} aria-label={`History for ${m.display_name}`}
          onClick={() => setHistory(m.model)}>History</Button>
      </div>
    ) },
  ];

  const d = q.data;
  const bad = d ? d.models.filter((m) => m.monitoring_enabled && ['UNAVAILABLE', 'AUTH_ERROR', 'CONFIGURATION_ERROR'].includes(m.status)) : [];
  const degraded = d ? d.models.filter((m) => m.monitoring_enabled && ['DEGRADED', 'RATE_LIMITED'].includes(m.status)) : [];

  return (
    <>
      <Card title="AI model health" padded={false}
        actions={d ? (
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs">
              <input type="checkbox" checked={d.settings.enabled} aria-label="Monitoring enabled"
                onChange={(e) => update('ai/monitor/settings', { enabled: e.target.checked }, '__global')} />
              Monitoring on
            </label>
            <Select aria-label="Default interval" value={d.settings.default_interval_s} className="h-8 w-28 text-xs"
              onChange={(e) => update('ai/monitor/settings', { default_interval_s: Number(e.target.value) }, '__global')}>
              {d.settings.intervals.map((i) => <option key={i} value={i}>{intervalLabel(i)}</option>)}
            </Select>
            <Button size="sm" variant="secondary" icon={<RotateCw className="h-3.5 w-3.5" aria-hidden />} onClick={q.reload}>Refresh</Button>
          </div>
        ) : undefined}>
        {q.loading && !d ? <div className="p-5"><Skeleton className="h-40" /></div> : q.error ? <ErrorState error={q.error} onRetry={q.reload} /> : (
          <>
            {bad.length ? (
              <div role="alert" className="mx-5 mt-4 rounded-lg border border-danger/40 bg-danger-soft px-4 py-2 text-sm text-on-danger-soft">
                Unavailable or failing: {bad.map((m) => `${m.display_name} (${statusText(m.status)})`).join(', ')}
              </div>
            ) : null}
            {degraded.length ? (
              <div role="status" className="mx-5 mt-4 rounded-lg border border-warning/40 bg-warning-soft px-4 py-2 text-sm text-on-warning-soft">
                Degraded or rate limited: {degraded.map((m) => m.display_name).join(', ')}
              </div>
            ) : null}
            {d!.scheduler.explanation ? (
              <p className="px-5 pt-4 text-sm text-muted">{d!.scheduler.explanation} The Auto-Pinger switch is in the mobile admin (AI Model Health).</p>
            ) : !d!.scheduler.running ? (
              <p className="px-5 pt-4 text-sm text-muted">
                The background scheduler is not running on this instance ({d!.scheduler.requested_by_environment ? 'another process holds the lock' : 'AI_MONITOR_SCHEDULER is not set'}).
                Statuses only change when you use Check now.
              </p>
            ) : null}
            <DataTable caption="AI model health" columns={cols} rows={d!.models} rowKey={(m) => m.model} />
            <p className="px-5 pb-4 pt-2 text-xs text-muted">
              Each check is a minimal request to the model (about {num(24)} output tokens), never a vocabulary prompt, and never changes routing.
              Check tokens are counted separately from normal usage, with a daily limit of {num(d!.token_budget.default_daily_tokens)} tokens.
              History is kept {d!.retention.days} days. {d!.scheduler.scope}
            </p>
          </>
        )}
      </Card>
      {history ? <HistoryPanel model={history} onClose={() => setHistory(null)} /> : null}
    </>
  );
}
