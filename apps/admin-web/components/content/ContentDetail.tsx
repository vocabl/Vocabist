'use client';

import { useParams } from 'next/navigation';
import { useState } from 'react';
import { Check, Pencil } from 'lucide-react';
import { Badge, Button, Card, StatusBadge, Textarea } from '@/components/ui/primitives';
import { Facts, PageHeader } from '@/components/ui/data';
import { ErrorState, LoadingRows } from '@/components/ui/states';
import { Dialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { GateList } from './GateList';
import { AuditList } from './AuditList';
import { ReviewActions } from './ReviewActions';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { editableJson, parseEdit } from '@/lib/client/content';
import { dateTime, titleCase } from '@/lib/client/format';
import type { AuditEntry, Comparison, Gate, Question, Scenario } from '@/types/api';

type Kind = 'scenarios' | 'comparisons';
type Detail = { scenario?: Scenario; comparison?: Comparison; readiness: Gate; audit: AuditEntry[] | null };

function Questions({ items }: { items: Question[] }) {
  return (
    <ol className="space-y-4 text-sm">
      {items.map((q, i) => (
        <li key={i} className="rounded-xl border border-border p-3">
          <p className="font-medium text-ink">{i + 1}. {q.prompt}</p>
          {q.type ? <p className="mt-0.5 text-xs text-muted">{titleCase(q.type)}</p> : null}
          <ul className="mt-2 space-y-1">
            {q.options.map((o, j) => (
              <li key={j} className={`flex items-start gap-2 rounded-md px-2 py-1 ${j === q.answer ? 'bg-success-soft text-success' : 'text-ink-2'}`}>
                {j === q.answer ? <Check className="mt-0.5 h-4 w-4 shrink-0" aria-label="Correct answer" /> : <span className="w-4" aria-hidden />}
                <span>{o}</span>
              </li>
            ))}
          </ul>
          {q.explanation ? <p className="mt-2 text-xs text-muted">{q.explanation}</p> : null}
        </li>
      ))}
    </ol>
  );
}

function Regional({ notes }: { notes: { variant: string; note: string }[] }) {
  if (!notes?.length) return <p className="text-sm text-muted">None.</p>;
  return <ul className="space-y-1.5 text-sm">{notes.map((r, i) => <li key={i}><span className="font-medium">{titleCase(r.variant)}:</span> {r.note}</li>)}</ul>;
}

function ScenarioBody({ s }: { s: Scenario }) {
  return (
    <>
      <Card title="Situation">
        <p className="text-sm text-ink-2"><span className="font-medium text-ink">Objective: </span>{s.objective}</p>
        <p className="mt-2 text-sm text-ink-2">{s.context}</p>
      </Card>
      <Card title="Conversation">
        <ol className="space-y-2 text-sm">
          {s.dialogue.map((d, i) => (
            <li key={i} className="flex gap-3"><span className="w-24 shrink-0 font-medium text-brand">{d.speaker}</span><span className="text-ink-2">{d.text}</span></li>
          ))}
        </ol>
      </Card>
      <Card title="Questions"><Questions items={s.questions} /></Card>
      <Card title="Language">
        <Facts items={[
          ['Key expressions', s.key_expressions.length ? <div key="k" className="flex flex-wrap gap-1.5">{s.key_expressions.map((e) => <Badge key={e}>{e}</Badge>)}</div> : '—'],
          ['Vocabulary', s.vocabulary.length ? <ul key="v" className="space-y-1">{s.vocabulary.map((v) => <li key={v.headword}><span className="font-medium">{v.headword}</span>: {v.note}</li>)}</ul> : '—'],
        ]} />
      </Card>
      {s.response_tasks?.length ? (
        <Card title="Reply tasks">
          <ul className="space-y-3 text-sm">{s.response_tasks.map((t, i) => (
            <li key={i}><p className="text-ink-2">“{t.turn}”</p><p className="mt-1 text-muted">{t.prompt}</p>
              <p className="mt-1"><span className="font-medium">Model answer:</span> {t.model_answer}</p></li>
          ))}</ul>
          {s.writing_task?.prompt ? <p className="mt-3 text-sm"><span className="font-medium">Writing task:</span> {s.writing_task.prompt}</p> : null}
        </Card>
      ) : null}
      <Card title="Regional notes"><Regional notes={s.regional_notes} /></Card>
    </>
  );
}

function ComparisonBody({ c }: { c: Comparison }) {
  return (
    <>
      <Card title="The difference"><p className="text-sm text-ink-2">{c.summary}</p></Card>
      <div className="grid gap-4 md:grid-cols-2">
        {c.items.map((it) => (
          <Card key={it.headword} title={<span className="font-display text-lg">{it.headword}</span>}>
            <div className="space-y-2 text-sm">
              {it.part_of_speech ? <Badge>{it.part_of_speech}</Badge> : null}
              <p className="text-ink">{it.meaning}</p>
              {it.use ? <p className="text-ink-2"><span className="font-medium">When to use it:</span> {it.use}</p> : null}
              {it.grammar ? <p className="text-xs text-muted">{it.grammar}</p> : null}
              <ul className="space-y-1">{(it.examples?.length ? it.examples : it.example ? [it.example] : []).map((e) => (
                <li key={e} className="italic text-ink-2">“{e}”</li>))}</ul>
            </div>
          </Card>
        ))}
      </div>
      <Card title="Typical mistakes">
        <ul className="space-y-2 text-sm">{c.typical_errors.map((e, i) => (
          <li key={i}><p className="text-danger">✗ {e.wrong}</p><p className="text-success">✓ {e.right}</p></li>))}</ul>
      </Card>
      <Card title="Exercise"><Questions items={c.questions} /></Card>
      <Card title="Regional notes"><Regional notes={c.regional_notes} /></Card>
    </>
  );
}

export function ContentDetail({ kind }: { kind: Kind }) {
  const { id } = useParams<{ id: string }>();
  const recId = decodeURIComponent(id);
  const path = `${kind}/${encodeURIComponent(recId)}`;
  const d = useApi(path, (s) => adminGet<Detail>(path, undefined, s));
  const [editing, setEditing] = useState(false);
  const label = kind === 'scenarios' ? 'Real-world English' : 'Confused words';
  const route = kind === 'scenarios' ? '/situations' : '/comparisons';

  if (d.loading && !d.data) return <Card><LoadingRows rows={8} /></Card>;
  if (d.error) return <Card><ErrorState error={d.error} onRetry={d.reload} /></Card>;
  const rec = (kind === 'scenarios' ? d.data!.scenario : d.data!.comparison)!;
  const auditState = { data: d.data!.audit ?? [], error: null, loading: false, reload: d.reload };

  return (
    <>
      <PageHeader title={rec.title} crumbs={[{ label: 'Overview', href: '/' }, { label, href: route }, { label: rec.title }]}
        actions={<>
          <Button variant="secondary" icon={<Pencil className="h-4 w-4" aria-hidden />} onClick={() => setEditing(true)}>Edit</Button>
          <ReviewActions kind={kind === 'scenarios' ? 'scenario' : 'comparison'} id={rec.id} status={rec.status} provenance={rec.provenance} onDone={d.reload} />
        </>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {kind === 'scenarios' ? <ScenarioBody s={rec as Scenario} /> : <ComparisonBody c={rec as Comparison} />}
        </div>
        <div className="space-y-6">
          <Card title="Status">
            <Facts items={[['Status', <StatusBadge key="s" status={rec.status} />], ['Source', titleCase(rec.provenance)], ['Level', rec.level],
              ...(kind === 'scenarios' ? [['Category', titleCase((rec as Scenario).category)] as [string, string]] : []),
              ['Reviewed by', rec.reviewed_by ?? '—'], ['Reviewed', dateTime(rec.reviewed_at)], ['ID', <code key="i" className="text-xs">{rec.id}</code>]]} />
          </Card>
          <Card title="Publish checks"><GateList gate={d.data!.readiness} /></Card>
          <Card title="History"><AuditList state={auditState} /></Card>
        </div>
      </div>
      <EditJson open={editing} kind={kind} record={rec as unknown as Record<string, unknown>} onClose={() => setEditing(false)}
        onSaved={() => { setEditing(false); d.reload(); }} />
    </>
  );
}

function EditJson({ open, kind, record, onClose, onSaved }: { open: boolean; kind: Kind; record: Record<string, unknown>; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const value = text ?? editableJson(kind, record);
  const save = async () => {
    const p = parseEdit(kind, value, record);
    if (!p.ok) { setError(p.error); return; }
    setBusy(true);
    setError(null);
    try {
      await adminSend('PATCH', `${kind}/${encodeURIComponent(String(record.id))}`, p.changes);
      toast.show(`Saved: ${Object.keys(p.changes).join(', ')}`, 'success');
      setText(null);
      onSaved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Saving failed.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onClose={() => { if (!busy) { setText(null); setError(null); onClose(); } }} wide title="Edit content"
      description="Editable fields only, as JSON. The backend validates the change; a published item must keep passing the publish checks."
      footer={<><Button variant="secondary" onClick={() => { setText(null); setError(null); onClose(); }} disabled={busy}>Cancel</Button>
        <Button onClick={save} loading={busy}>Save changes</Button></>}>
      {error ? <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-on-danger-soft">{error}</p> : null}
      <Textarea aria-label="Content as JSON" value={value} onChange={(e) => setText(e.target.value)} spellCheck={false}
        className="min-h-[420px] font-mono text-xs" />
    </Dialog>
  );
}
