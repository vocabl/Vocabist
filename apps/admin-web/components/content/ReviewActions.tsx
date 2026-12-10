'use client';

import { useState } from 'react';
import { Archive, CheckCircle2 } from 'lucide-react';
import { Button, Checkbox, Field, Textarea } from '@/components/ui/primitives';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { ApiError, adminSend, gateCodes } from '@/lib/client/api';
import { qualityText } from '@/lib/client/format';

export type ReviewKind = 'word' | 'scenario' | 'comparison';

/** Backend endpoints per kind (backend/admin_routes.py). Reject = archive with a reason. */
export function reviewEndpoints(kind: ReviewKind, id: string): { publish: string; reject: string } {
  const e = encodeURIComponent(id);
  if (kind === 'word') return { publish: `vocabulary/${e}/publish`, reject: `vocabulary/${e}/reject` };
  if (kind === 'scenario') return { publish: `scenarios/${e}/publish`, reject: `scenarios/${e}/archive` };
  return { publish: `comparisons/${e}/publish`, reject: `comparisons/${e}/archive` };
}

/** Publishing always goes through the backend gate; AI-written content also needs "I reviewed this". */
export function ReviewActions({ kind, id, status, provenance, onDone }: {
  kind: ReviewKind; id: string; status: string | null | undefined; provenance: string | null | undefined; onDone: () => void;
}) {
  const toast = useToast();
  const [dialog, setDialog] = useState<'publish' | 'reject' | null>(null);
  const [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [blocking, setBlocking] = useState<string[]>([]);
  const ai = provenance === 'AI_GENERATED';
  const ep = reviewEndpoints(kind, id);

  const close = () => { if (!busy) { setDialog(null); setBlocking([]); } };

  const publish = async () => {
    setBusy(true);
    setBlocking([]);
    try {
      await adminSend('POST', ep.publish, { reviewed });
      toast.show('Published. Learners can now see it.', 'success');
      setDialog(null);
      onDone();
    } catch (e) {
      const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
      if (codes.length) setBlocking(codes);
      else toast.show(e instanceof Error ? e.message : 'Publishing failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const reject = async () => {
    setBusy(true);
    try {
      await adminSend('POST', ep.reject, { reason: reason.trim() });
      toast.show(kind === 'word' ? 'Rejected (archived).' : 'Archived.', 'success');
      setDialog(null);
      setReason('');
      onDone();
    } catch (e) {
      toast.show(e instanceof Error ? e.message : 'The change failed.', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap gap-2">
      {status !== 'PUBLISHED' && status !== 'ARCHIVED' ? (
        <Button icon={<CheckCircle2 className="h-4 w-4" aria-hidden />} onClick={() => { setReviewed(false); setDialog('publish'); }}>
          Review and publish
        </Button>
      ) : null}
      {status !== 'ARCHIVED' ? (
        <Button variant="secondary" icon={<Archive className="h-4 w-4" aria-hidden />} onClick={() => setDialog('reject')}>
          {status === 'PUBLISHED' ? 'Unpublish (archive)' : 'Reject'}
        </Button>
      ) : null}

      <ConfirmDialog open={dialog === 'publish'} onClose={close} onConfirm={publish} busy={busy} confirmLabel="Publish"
        confirmDisabled={ai && !reviewed} title="Publish to learners?"
        description="The backend runs its publish checks again. Published content is visible to every learner.">
        {ai ? (
          <Checkbox id="reviewed" checked={reviewed} onChange={setReviewed}
            label="I reviewed this AI-written content: the English is natural, and the answers and explanations are correct." />
        ) : null}
        {blocking.length ? (
          <div role="alert" className="rounded-lg bg-danger-soft p-3 text-sm text-on-danger-soft">
            <p className="font-medium">Not published. Fix these first:</p>
            <ul className="mt-1 list-disc pl-5">{blocking.map((c) => <li key={c}>{qualityText(c)}</li>)}</ul>
          </div>
        ) : null}
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'reject'} onClose={close} onConfirm={reject} busy={busy} danger
        confirmLabel={status === 'PUBLISHED' ? 'Archive' : 'Reject'} confirmDisabled={reason.trim().length < 3}
        title={status === 'PUBLISHED' ? 'Remove from learners?' : 'Reject this item?'}
        description="It is archived (not deleted) and the reason is kept in the audit log.">
        <Field label="Reason" htmlFor="reason" hint="At least 3 characters. Stored in the audit log.">
          <Textarea id="reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
        </Field>
      </ConfirmDialog>
    </div>
  );
}
