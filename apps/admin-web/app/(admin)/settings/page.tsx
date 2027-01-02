'use client';

import { useState } from 'react';
import { Card, Field, HealthBadge, Skeleton, Textarea } from '@/components/ui/primitives';
import { useAdmin } from '@/components/shell/AdminContext';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import Link from 'next/link';
import { ErrorState } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { titleCase } from '@/lib/client/format';
import type { ModelInfo, RouteInfo } from '@/types/api';

const PROTECTED_FALLBACK = new Set(['nemotron-lightning', 'nemotron-bolt']);
const isProtectedModel = (m: ModelInfo | null | undefined) => !!m && (typeof m.protected === 'boolean' ? m.protected : PROTECTED_FALLBACK.has(m.key));

export default function SettingsPage() {
  const toast = useToast();
  const models = useApi('models', (s) => adminGet<{ models: ModelInfo[] }>('ai/models', undefined, s));
  const routing = useApi('routing', (s) => adminGet<{ routing: RouteInfo[]; tasks: string[] }>('ai/routing', undefined, s));
  const [pending, setPending] = useState<ModelInfo | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const { can } = useAdmin();
  // D-11: disabling a protected model (Lightning, Bolt, or AI_PROTECTED_MODELS) requires ai.protected, step-up and a reason
  const protectedChange = !!pending?.enabled && isProtectedModel(pending);

  const toggle = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      // SEC-09: the version the admin saw; a concurrent change answers 409 instead of being overwritten
      await adminSend('POST', `ai/models/${encodeURIComponent(pending.key)}/toggle`, {
        enabled: !pending.enabled,
        ...(typeof pending.settings_version === 'number' ? { expected_version: pending.settings_version } : {}),
        ...(protectedChange ? { reason: reason.trim() } : {}),
      });
      toast.show(`${pending.display_name} ${pending.enabled ? 'disabled' : 'enabled'}.`, 'success');
      setPending(null);
      setReason('');
      models.reload();
      routing.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const mCols: Column<ModelInfo>[] = [
    { key: 'name', header: 'Model', cell: (m) => <div><p className="font-medium text-ink">{m.display_name}</p><p className="text-xs text-muted">{m.model_id}</p></div> },
    { key: 'cap', header: 'Capabilities', hideOnMobile: true, cell: (m) => m.capabilities.map(titleCase).join(', ') },
    { key: 'on', header: 'Enabled', cell: (m) => (
      <button type="button" role="switch" aria-checked={m.enabled} aria-label={`${m.enabled ? 'Disable' : 'Enable'} ${m.display_name}`}
        onClick={() => setPending(m)} disabled={!can('ai.configure') || (m.enabled && isProtectedModel(m) && !can('ai.protected'))}
        title={isProtectedModel(m) ? 'Protected model: changes need ai.protected, re-authentication and a reason' : undefined}
        className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${m.enabled ? 'bg-brand' : 'bg-border-strong'}`}>
        <span className={`inline-block h-5 w-5 transform rounded-full bg-surface-2 shadow transition-transform ${m.enabled ? 'translate-x-5' : 'translate-x-0.5'}`} />
      </button>
    ) },
  ];
  const rCols: Column<RouteInfo>[] = [
    { key: 'task', header: 'Task', cell: (r) => <span className="font-medium text-ink">{titleCase(r.task)}</span> },
    { key: 'chain', header: 'Model order (first available is used)', cell: (r) => r.chain.join(' → ') || '—' },
    { key: 'state', header: 'State', cell: (r) => <HealthBadge state={r.invalid_models.length ? 'bad' : r.enabled ? 'ok' : 'unknown'}
      okText={r.is_override ? 'Custom' : 'Default'} badText="Invalid model" unknownText="Disabled" /> },
  ];

  return (
    <>
      <PageHeader title="Settings" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Settings' }]}
        description="Only settings the backend supports. Each change takes effect on the backend immediately and is recorded there." />

      <Card title="AI models" padded={false}>
        {models.loading && !models.data ? <div className="p-5"><Skeleton className="h-40" /></div> : models.error ? <ErrorState error={models.error} onRetry={models.reload} />
          : <DataTable caption="AI models" columns={mCols} rows={models.data!.models} rowKey={(m) => m.key} />}
      </Card>

      <Card className="mt-6" title="Task routing" padded={false}>
        {routing.loading && !routing.data ? <div className="p-5"><Skeleton className="h-40" /></div> : routing.error ? <ErrorState error={routing.error} onRetry={routing.reload} />
          : <DataTable caption="Task routing" columns={rCols} rows={routing.data!.routing} rowKey={(r) => r.task} />}
        <p className="px-5 pb-4 text-xs text-muted">Routing is shown read-only here. Changes that demote or remove Nemotron Lightning or Bolt need the ai.protected permission, re-authentication and a reason on the backend.</p>
      </Card>

      <Card className="mt-6" title="Related settings">
        <ul className="space-y-2 text-sm">
          <li><Link className="text-brand hover:underline" href="/flags">Feature flags</Link> <span className="text-muted">· server-evaluated switches from a fixed catalogue</span></li>
          <li><Link className="text-brand hover:underline" href="/announcements">Announcements</Link> <span className="text-muted">· in-app banners, no notifications</span></li>
          <li><Link className="text-brand hover:underline" href="/admins">Admins and roles</Link> <span className="text-muted">· read-only; roles are set in the hosting environment</span></li>
          <li className="text-muted">Subscription prices and plans are configured with the payment provider, not here.</li>
        </ul>
      </Card>

      <ConfirmDialog open={!!pending} onClose={() => { setPending(null); setReason(''); }} onConfirm={toggle} busy={busy} danger={!!pending?.enabled}
        confirmDisabled={protectedChange && reason.trim().length < 3}
        confirmLabel={pending?.enabled ? 'Disable' : 'Enable'} title={`${pending?.enabled ? 'Disable' : 'Enable'} ${pending?.display_name ?? ''}?`}
        description={pending?.enabled ? 'Tasks routed to this model use the next model in their chain, or fail if there is none.'
          : 'Tasks whose routing includes this model can use it again.'}>
        {protectedChange ? (
          <Field label="Reason (required for a protected model)" htmlFor="protected-reason" hint="3–500 characters. Kept in the audit log.">
            <Textarea id="protected-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
          </Field>
        ) : null}
      </ConfirmDialog>
    </>
  );
}
