'use client';

import { ErrorState, LoadingRows } from '@/components/ui/states';
import { dateTime, statusLabel, titleCase } from '@/lib/client/format';
import type { ApiState } from '@/hooks/useApi';
import type { AuditEntry } from '@/types/api';

export function AuditList({ state }: { state: ApiState<{ available?: boolean; entries: AuditEntry[] } | AuditEntry[] | null> }) {
  if (state.loading && !state.data) return <LoadingRows rows={3} />;
  if (state.error) return <ErrorState error={state.error} onRetry={state.reload} />;
  const entries = Array.isArray(state.data) ? state.data : state.data?.entries ?? [];
  if (!entries.length) return <p className="text-sm text-muted">No recorded changes.</p>;
  return (
    <ol className="space-y-3 text-sm">
      {entries.slice(0, 20).map((a, i) => (
        <li key={String(a.id ?? i)} className="border-l-2 border-border pl-3">
          <p className="text-ink">
            <span className="font-medium">{titleCase(a.action)}</span>
            {a.to_status ? <span className="text-muted"> → {statusLabel(a.to_status)}</span> : null}
          </p>
          <p className="text-xs text-muted">{dateTime(a.created_at)} · {a.actor}{a.reason ? ` · “${a.reason}”` : ''}</p>
        </li>
      ))}
    </ol>
  );
}
