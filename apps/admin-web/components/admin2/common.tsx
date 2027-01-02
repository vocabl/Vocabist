'use client';

// Shared Admin 2.0 building blocks: async sections, reason dialogs, time-series charts, range picker, audit timeline.
import { useState, type ReactNode } from 'react';
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Badge, Field, Select, Skeleton, Textarea } from '@/components/ui/primitives';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { EmptyState, ErrorState } from '@/components/ui/states';
import type { ApiState } from '@/hooks/useApi';
import { dateTime, titleCase } from '@/lib/client/format';

/** Loading, error and empty states around one API result. */
export function Async<T>({ state, children, empty, skeleton = 'h-40' }: {
  state: ApiState<T>; children: (data: T) => ReactNode; empty?: (data: T) => boolean; skeleton?: string;
}) {
  if (state.loading && !state.data) return <Skeleton className={skeleton} />;
  if (state.error) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return null;
  if (empty?.(state.data)) return <EmptyState title="Nothing to show yet" description="No recorded data matches." />;
  return <>{children(state.data)}</>;
}

/** A confirmation that needs a reason (kept in the audit log). */
export function ReasonDialog({ open, onClose, onConfirm, title, description, confirmLabel, danger, busy, children, min = 3 }: {
  open: boolean; onClose: () => void; onConfirm: (reason: string) => void | Promise<void>; title: string; description?: string;
  confirmLabel: string; danger?: boolean; busy?: boolean; children?: ReactNode; min?: number;
}) {
  const [reason, setReason] = useState('');
  const close = () => { setReason(''); onClose(); };
  return (
    <ConfirmDialog open={open} onClose={close} onConfirm={async () => { await onConfirm(reason.trim()); setReason(''); }}
      title={title} description={description} confirmLabel={confirmLabel} danger={danger} busy={busy}
      confirmDisabled={reason.trim().length < min || reason.trim().length > 500}>
      <div className="grid gap-4">
        {children}
        <Field label="Reason" htmlFor="reason-dialog-text" hint={`${min}–500 characters. Kept in the audit log.`}>
          <Textarea id="reason-dialog-text" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
        </Field>
      </div>
    </ConfirmDialog>
  );
}

const COLORS = ['rgb(var(--brand))', 'rgb(var(--accent))', 'rgb(var(--success))', 'rgb(var(--muted))'];
const tooltip = { background: 'rgb(var(--surface-2))', border: '1px solid rgb(var(--border))', borderRadius: 12, color: 'rgb(var(--ink))' };

/** A daily line chart with a text summary for screen readers. */
export function SeriesChart<T extends { date: string }>({ data, series, label, height = 240 }: {
  data: T[]; series: { key: keyof T & string; label: string }[]; label: string; height?: number;
}) {
  if (!data.length) return <EmptyState title="No days in range" />;
  const totals = series.map((s) => `${s.label}: ${data.reduce((n, d) => n + Number(d[s.key] ?? 0), 0)}`).join(', ');
  return (
    <figure>
      <div style={{ height }} role="img" aria-label={`${label}. Totals over the range: ${totals}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ left: -12, right: 12, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--border))" vertical={false} />
            <XAxis dataKey="date" tickFormatter={(d: string) => d.slice(5)} tick={{ fill: 'rgb(var(--muted))', fontSize: 11 }}
              axisLine={false} tickLine={false} minTickGap={16} />
            <YAxis allowDecimals={false} tick={{ fill: 'rgb(var(--muted))', fontSize: 11 }} axisLine={false} tickLine={false} />
            <Tooltip contentStyle={tooltip} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {series.map((s, i) => (
              <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={COLORS[i % COLORS.length]} strokeWidth={2} dot={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="sr-only">{totals}</figcaption>
    </figure>
  );
}

export const RANGES = [{ days: 7, label: 'Last 7 days' }, { days: 30, label: 'Last 30 days' }, { days: 90, label: 'Last 90 days' },
  { days: 365, label: 'Last 12 months' }] as const;

export function rangeQuery(days: number): { from: string; to: string } {
  const to = new Date();
  const from = new Date(to.getTime() - (days - 1) * 86400000);
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  return { from: iso(from), to: iso(to) };
}

export function RangePicker({ value, onChange, id = 'range' }: { value: number; onChange: (d: number) => void; id?: string }) {
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-sm text-muted">Date range</label>
      <Select id={id} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-40">
        {RANGES.map((r) => <option key={r.days} value={r.days}>{r.label}</option>)}
      </Select>
    </div>
  );
}

const RESULT_TONE: Record<string, 'success' | 'danger' | 'neutral' | 'accent'> = {
  succeeded: 'success', refused: 'danger', failed: 'danger', requested: 'neutral', observed: 'accent',
};

/** A vertical audit timeline. */
export function Timeline({ entries }: { entries: { at: string; action: string; actor: string; result?: string; reason?: string | null;
  subject?: string | null; extra?: ReactNode }[] }) {
  if (!entries.length) return <EmptyState title="No recorded history" description="Only actions that were recorded are shown." />;
  return (
    <ol className="relative space-y-4 border-l border-border pl-5">
      {entries.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative">
          <span className="absolute -left-[25px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-surface-2 bg-brand" aria-hidden />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium text-ink">{e.action}</span>
            {e.result ? <Badge tone={RESULT_TONE[e.result] ?? 'neutral'}>{titleCase(e.result)}</Badge> : null}
            {e.subject ? <code className="text-xs text-muted">{e.subject}</code> : null}
          </div>
          <p className="text-xs text-muted">{dateTime(e.at)} · {e.actor}</p>
          {e.reason ? <p className="mt-1 text-sm text-ink-2">“{e.reason}”</p> : null}
          {e.extra}
        </li>
      ))}
    </ol>
  );
}
