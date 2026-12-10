'use client';

import type { ReactNode } from 'react';
import { AlertTriangle, Inbox, PlugZap, RotateCw } from 'lucide-react';
import { Button, Skeleton } from './primitives';
import type { ApiError } from '@/lib/client/api';

export function EmptyState({ title, description, action, icon }: { title: string; description?: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center" data-testid="empty-state">
      <div className="mb-1 rounded-full bg-surface-3 p-3 text-muted">{icon ?? <Inbox className="h-6 w-6" aria-hidden />}</div>
      <p className="font-medium text-ink">{title}</p>
      {description ? <p className="max-w-md text-sm text-muted">{description}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = 'This could not be loaded' }: { error: ApiError | Error | null; onRetry?: () => void; title?: string }) {
  return (
    <div role="alert" className="flex flex-col items-center justify-center gap-2 px-6 py-10 text-center" data-testid="error-state">
      <div className="mb-1 rounded-full bg-danger-soft p-3 text-on-danger-soft"><AlertTriangle className="h-6 w-6" aria-hidden /></div>
      <p className="font-medium text-ink">{title}</p>
      <p className="max-w-md text-sm text-muted">{error?.message ?? 'Something went wrong.'}</p>
      {onRetry ? <Button variant="secondary" size="sm" icon={<RotateCw className="h-4 w-4" aria-hidden />} onClick={onRetry}>Try again</Button> : null}
    </div>
  );
}

/** A metric the backend does not provide. Never replaced by an estimate. */
export function NotAvailable({ reason }: { reason: string }) {
  return (
    <div className="flex items-start gap-2 text-sm text-muted" data-testid="not-available">
      <PlugZap className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <span><span className="font-medium text-ink-2">Not available.</span> {reason}</span>
    </div>
  );
}

export function LoadingRows({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-5" role="status" aria-label="Loading" data-testid="loading-rows">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-10 w-full" />)}
    </div>
  );
}
