/**
 * Display helpers for admin AI vocabulary generation jobs (pure; unit-tested).
 *
 * The target counter is `valid_count`: NEW, VALID, UNIQUE words saved by the job.
 * Duplicates and rejected entries never count. A job only shows 100% when its
 * status is COMPLETED.
 */

export type GenerationJobLike = {
  status: string;
  requested_count: number;
  valid_count: number;
  generated_count?: number;
  duplicate_count?: number;
  invalid_count?: number;
  remaining?: number;
  progress?: { done: number; total: number; percent: number; label: string };
  stop_reason?: string | null;
  stop_detail?: string | null;
  resumable?: boolean;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
};

export function jobProgress(job: GenerationJobLike) {
  const total = Math.max(0, Number(job.requested_count) || 0);
  const done = Math.min(total, Math.max(0, Number(job.valid_count) || 0));
  let percent = total ? Math.floor((100 * done) / total) : 0;
  if (job.status !== 'COMPLETED') percent = Math.min(percent, 99);
  return {
    done,
    total,
    percent,
    remaining: Math.max(0, total - done),
    label: `${done} / ${total} unique words generated`,
  };
}

const REASONS: Record<string, string> = {
  target_reached: 'All requested words were saved.',
  cancelled: 'Cancelled by an administrator.',
  candidate_budget_exhausted: 'Stopped: too many duplicates or rejected words for the candidate budget.',
  batch_limit: 'Stopped at the per-run model call limit.',
  time_limit: 'Stopped at the run time limit.',
  saturated: 'Stopped: the model kept proposing words that already exist.',
  provider_unavailable: 'Stopped: the AI models kept failing.',
  provider_configuration: 'Stopped: the AI provider is not configured or rejected the request.',
  database_error: 'Stopped: the database failed while saving words.',
  interrupted: 'Interrupted: the server restarted while the job was running.',
  internal_error: 'Stopped: unexpected error in the generation worker.',
  token_budget_exhausted: 'Stopped: the token budget for this job is used up.',
  cost_budget_exhausted: 'Stopped: the cost budget for this job is used up.',
};

export type JobTokens = { prompt?: number; completion?: number; total?: number;
  failed_calls_total?: number; estimated_total?: number };

/** "12,400 tokens (1,300 in failed calls, 800 estimated)" or null when nothing was used. */
export function tokenSummary(t?: JobTokens | null): string | null {
  const total = Math.max(0, Number(t?.total) || 0);
  if (!total) return null;
  const fmt = (n: number) => n.toLocaleString('en-US');
  const parts: string[] = [];
  if (t?.failed_calls_total) parts.push(`${fmt(t.failed_calls_total)} in failed calls`);
  if (t?.estimated_total) parts.push(`${fmt(t.estimated_total)} estimated`);
  return `${fmt(total)} tokens${parts.length ? ` (${parts.join(', ')})` : ''}`;
}

/** Per-model call counts, most used first: "nemotron-lightning 12 calls (2 failed)". */
export function modelCallLines(mc?: Record<string, { calls: number; failures: number; tokens: number }> | null): string[] {
  return Object.entries(mc ?? {})
    .sort((a, b) => (b[1].calls || 0) - (a[1].calls || 0) || a[0].localeCompare(b[0]))
    .map(([m, v]) => `${m} ${v.calls} call${v.calls === 1 ? '' : 's'}${v.failures ? ` (${v.failures} failed)` : ''}`);
}

/** Current state in words, including a RUNNING job whose worker stopped (lease expired). */
export function jobStateText(job: { status: string; lease_expired?: boolean; has_worker?: boolean }): string {
  if (job.status === 'RUNNING' && job.lease_expired) return 'Running: worker stopped, waiting for recovery';
  if (job.status === 'QUEUED') return job.lease_expired ? 'Queued: waiting for recovery' : 'Queued';
  const map: Record<string, string> = { RUNNING: 'Running', COMPLETED: 'Completed', PARTIAL: 'Partial',
    FAILED: 'Failed', CANCELLED: 'Cancelled' };
  return map[job.status] ?? job.status;
}

/** One-line reason for a finished job; the server's sentence when it has one. */
export function stopReasonText(job: Pick<GenerationJobLike, 'stop_reason' | 'stop_detail'>): string | null {
  if (job.stop_detail) return job.stop_detail;
  if (!job.stop_reason) return null;
  return REASONS[job.stop_reason] ?? job.stop_reason;
}

export function canResume(job: GenerationJobLike): boolean {
  if (typeof job.resumable === 'boolean') return job.resumable;
  return (job.status === 'PARTIAL' || job.status === 'FAILED') && (job.valid_count || 0) < (job.requested_count || 0);
}

export function canCancel(job: Pick<GenerationJobLike, 'status'>): boolean {
  return job.status === 'RUNNING' || job.status === 'QUEUED';
}

/** "2026-12-06 14:03" in UTC, or '-' when missing/unparseable. */
export function formatJobTime(iso?: string | null): string {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '-';
  return d.toISOString().slice(0, 16).replace('T', ' ');
}
