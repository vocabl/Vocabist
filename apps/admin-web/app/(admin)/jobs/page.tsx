'use client';

import { useState } from 'react';
import { Badge, Button, Card } from '@/components/ui/primitives';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, num, titleCase } from '@/lib/client/format';

type Job = { id: string; status: string; params?: { count?: number; cefr?: string; topic?: string }; requested_count: number; valid_count: number;
  invalid_count: number; duplicate_count: number; model?: string; created_at: string; completed_at?: string | null; last_error?: string | null;
  resumable?: boolean; progress?: { percent: number; label: string }; tokens?: { total: number } };
const TONE: Record<string, 'success' | 'danger' | 'warning' | 'neutral'> = { COMPLETED: 'success', FAILED: 'danger', PARTIAL: 'warning', RUNNING: 'neutral', QUEUED: 'neutral', CANCELLED: 'neutral' };

export default function JobsPage() {
  const { can } = useAdmin();
  const toast = useToast();
  const jobs = useApi(can('ai.read') ? 'jobs' : null, (s) => adminGet<{ jobs: Job[] }>('ai/jobs', undefined, s));
  const [pending, setPending] = useState<{ job: Job; action: 'cancel' | 'resume' } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      await adminSend('POST', `ai/jobs/${encodeURIComponent(pending.job.id)}/${pending.action}`, {});
      toast.show(pending.action === 'cancel' ? 'Job cancelled' : 'Job resumed', 'success');
      setPending(null); jobs.reload();
    } catch (e) { toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error'); }
    finally { setBusy(false); }
  };
  const cols: Column<Job>[] = [
    { key: 'c', header: 'Created', cell: (j) => dateTime(j.created_at) },
    { key: 's', header: 'Status', cell: (j) => <Badge tone={TONE[j.status] ?? 'neutral'}>{titleCase(j.status)}</Badge> },
    { key: 'p', header: 'Request', hideOnMobile: true, cell: (j) => `${num(j.params?.count ?? j.requested_count)} words${j.params?.cefr ? ` · ${j.params.cefr}` : ''}${j.params?.topic ? ` · ${j.params.topic}` : ''}` },
    { key: 'r', header: 'Saved to review', cell: (j) => `${num(j.valid_count)} / ${num(j.requested_count)}` },
    { key: 'e', header: 'Problems', hideOnMobile: true, cell: (j) => j.last_error ? <span className="text-xs text-danger">{j.last_error.slice(0, 80)}</span> : `${num(j.invalid_count)} invalid · ${num(j.duplicate_count)} duplicates` },
    { key: 'a', header: '', cell: (j) => can('ai.jobs.run') ? (
      j.status === 'RUNNING' || j.status === 'QUEUED' ? <Button size="sm" variant="secondary" onClick={() => setPending({ job: j, action: 'cancel' })}>Cancel</Button>
        : j.resumable ? <Button size="sm" variant="secondary" onClick={() => setPending({ job: j, action: 'resume' })}>Resume</Button> : null) : null },
  ];
  if (!can('ai.read')) return (<><PageHeader title="Generation jobs" /><Card><NotAvailable reason="Your role does not include AI jobs." /></Card></>);
  return (
    <>
      <PageHeader title="Generation jobs" crumbs={[{ label: 'Content' }, { label: 'Generation jobs' }]}
        description="AI vocabulary generation. Generated words always land in review; nothing is published automatically. New jobs are started from the mobile admin's Vocabulary Generator." />
      <Card padded={false}>
        {jobs.loading && !jobs.data ? <div className="p-5"><LoadingRows /></div> : jobs.error ? <ErrorState error={jobs.error} onRetry={jobs.reload} />
          : jobs.data?.jobs.length ? <DataTable caption="Generation jobs" columns={cols} rows={jobs.data.jobs} rowKey={(j) => j.id} /> : <EmptyState title="No generation jobs" />}
      </Card>
      <ConfirmDialog open={!!pending} onClose={() => setPending(null)} onConfirm={run} busy={busy} danger={pending?.action === 'cancel'}
        confirmLabel={pending?.action === 'cancel' ? 'Cancel job' : 'Resume job'} title={pending?.action === 'cancel' ? 'Cancel this job?' : 'Resume this job?'}
        description={pending?.action === 'cancel' ? 'Words already saved stay in review.' : 'It continues for the remaining words with the same settings. New words land in review.'} />
    </>
  );
}
