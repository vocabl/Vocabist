'use client';

import { useState } from 'react';
import { ShieldAlert } from 'lucide-react';
import { Badge, Button, Card, Checkbox, Field, Input } from '@/components/ui/primitives';
import { DataTable, PageHeader, type Column } from '@/components/ui/data';
import { ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { useToast } from '@/components/ui/Toast';
import { ReasonDialog } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { dateTime, titleCase } from '@/lib/client/format';
import type { Flag } from '@/types/admin2';

const PLATFORMS = ['ios', 'android', 'web'];

export default function FlagsPage() {
  const { can } = useAdmin();
  const toast = useToast();
  const flags = useApi(can('flags.read') ? 'flags' : null, (s) => adminGet<{ flags: Flag[]; store_available: boolean; note: string }>('flags', undefined, s));
  const [edit, setEdit] = useState<Flag | null>(null);
  const [draft, setDraft] = useState<{ enabled: boolean; rollout: number; platforms: string[] }>({ enabled: false, rollout: 100, platforms: [] });
  const [busy, setBusy] = useState(false);

  const mayEdit = (f: Flag) => (f.privileged ? can('flags.manage_privileged') : can('flags.manage'));
  const start = (f: Flag) => { setEdit(f); setDraft({ enabled: !f.enabled, rollout: f.rollout_percent, platforms: f.platforms }); };
  const save = async (reason: string) => {
    if (!edit) return;
    setBusy(true);
    try {
      await adminSend('PUT', `flags/${edit.key}`, { enabled: draft.enabled, rollout_percent: draft.rollout, platforms: draft.platforms,
        expected_version: edit.version, reason });
      toast.show(`${edit.key} ${draft.enabled ? 'enabled' : 'disabled'}.`, 'success');
      setEdit(null);
      flags.reload();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'The change failed.', 'error');
    } finally { setBusy(false); }
  };

  const cols: Column<Flag>[] = [
    { key: 'k', header: 'Flag', cell: (f) => (
      <div><p className="font-medium text-ink"><code>{f.key}</code> {f.privileged ? <Badge tone="danger">Privileged</Badge> : null}</p>
        <p className="text-xs text-muted">{f.description}</p></div>) },
    { key: 's', header: 'Scope', hideOnMobile: true, cell: (f) => titleCase(f.scope) },
    { key: 'e', header: 'State', cell: (f) => <Badge tone={f.enabled ? 'success' : 'neutral'}>{f.enabled ? 'On' : 'Off'}</Badge> },
    { key: 'r', header: 'Rollout', hideOnMobile: true, cell: (f) => `${f.rollout_percent}%${f.platforms.length ? ` · ${f.platforms.join(', ')}` : ''}` },
    { key: 'u', header: 'Last change', hideOnMobile: true, cell: (f) => (f.stored ? `${dateTime(f.updated_at)} · ${f.updated_by}` : `Default (${f.default ? 'on' : 'off'})`) },
    { key: 'a', header: '', cell: (f) => mayEdit(f) ? <Button size="sm" variant="secondary" onClick={() => start(f)}>{f.enabled ? 'Turn off' : 'Turn on'}</Button>
      : <span className="text-xs text-muted">{f.privileged ? 'Super admin only' : 'Read-only'}</span> },
  ];

  if (!can('flags.read')) return (<><PageHeader title="Feature flags" /><Card><NotAvailable reason="Your role does not include feature flags." /></Card></>);
  return (
    <>
      <PageHeader title="Feature flags" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Feature flags' }]}
        description="Server-evaluated switches from a fixed catalogue. XP rules, FSRS scheduling, entitlements, CONTENT_AUDIO_TTS, protected AI models and admin roles can never be flags." />
      {flags.data && !flags.data.store_available ? <Card className="mb-4"><NotAvailable reason="Flag storage (migration 046) is not available, so every flag shows its code default and cannot be changed." /></Card> : null}
      <Card padded={false}>
        {flags.loading && !flags.data ? <div className="p-5"><LoadingRows /></div> : flags.error ? <ErrorState error={flags.error} onRetry={flags.reload} />
          : flags.data ? <DataTable caption="Feature flags" columns={cols} rows={flags.data.flags} rowKey={(f) => f.key} /> : null}
      </Card>
      <ReasonDialog open={!!edit} onClose={() => setEdit(null)} onConfirm={save} busy={busy} danger={!!edit?.privileged}
        confirmLabel="Save" title={`Change ${edit?.key ?? ''}?`}
        description={edit?.privileged ? 'A privileged flag: you will be asked to confirm your identity. The change is audited.' : 'The change takes effect within a few seconds and is audited.'}>
        {edit ? (
          <div className="grid gap-3">
            {edit.privileged ? <p className="flex items-center gap-2 text-sm text-danger"><ShieldAlert className="h-4 w-4" aria-hidden />{edit.description}</p> : null}
            <Checkbox id="flag-enabled" checked={draft.enabled} onChange={(v) => setDraft({ ...draft, enabled: v })} label="Enabled" />
            {edit.scope === 'learner' ? (
              <>
                <Field label="Rollout (% of accounts)" htmlFor="flag-rollout" hint="Stable per account: the same learners stay in as the percentage grows.">
                  <Input id="flag-rollout" type="number" min={0} max={100} value={draft.rollout} onChange={(e) => setDraft({ ...draft, rollout: Math.max(0, Math.min(100, Number(e.target.value))) })} /></Field>
                <fieldset><legend className="text-sm font-medium text-ink">Platforms (none = all)</legend>
                  <div className="mt-1 flex gap-4">{PLATFORMS.map((p) => (
                    <Checkbox key={p} id={`flag-pl-${p}`} checked={draft.platforms.includes(p)} label={p}
                      onChange={(v) => setDraft({ ...draft, platforms: v ? [...draft.platforms, p] : draft.platforms.filter((x) => x !== p) })} />))}</div>
                </fieldset>
              </>
            ) : null}
          </div>) : null}
      </ReasonDialog>
    </>
  );
}
