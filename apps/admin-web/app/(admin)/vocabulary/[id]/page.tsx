'use client';

import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Pencil } from 'lucide-react';
import { Badge, Button, Card, Field, Input, Select, StatusBadge, Textarea } from '@/components/ui/primitives';
import { Facts, PageHeader } from '@/components/ui/data';
import { ErrorState, LoadingRows } from '@/components/ui/states';
import { Dialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { GateList } from '@/components/content/GateList';
import { AuditList } from '@/components/content/AuditList';
import { ReviewActions } from '@/components/content/ReviewActions';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet, adminSend } from '@/lib/client/api';
import { LEVELS, WORD_FORM_FIELDS, wordChanges, type WordFormField } from '@/lib/client/content';
import { dateTime, titleCase } from '@/lib/client/format';
import type { AuditEntry, Word, WordDetail } from '@/types/api';

const LABELS: Record<WordFormField, string> = {
  simple_definition: 'Definition', easy_meaning: 'Easy meaning', example: 'Example', easy_example: 'Easy example',
  phonetic_us: 'IPA (US)', phonetic_uk: 'IPA (UK)', part_of_speech: 'Part of speech', cefr: 'CEFR level',
  usage_notes: 'Usage notes', common_mistakes: 'Common mistakes',
};

function List({ items }: { items: string[] | null | undefined }) {
  return items?.length ? <div className="flex flex-wrap gap-1.5">{items.map((s) => <Badge key={s}>{s}</Badge>)}</div> : <span className="text-muted">—</span>;
}

export default function WordPage() {
  const { id } = useParams<{ id: string }>();
  const wordId = decodeURIComponent(id);
  const detail = useApi(`word:${wordId}`, (s) => adminGet<WordDetail>(`vocabulary/${encodeURIComponent(wordId)}`, undefined, s));
  const audit = useApi(`audit:${wordId}`, (s) => adminGet<{ available: boolean; entries: AuditEntry[] }>(`vocabulary/${encodeURIComponent(wordId)}/audit`, undefined, s));
  const [editing, setEditing] = useState(false);
  const reload = () => { detail.reload(); audit.reload(); };

  if (detail.loading && !detail.data) return <Card><LoadingRows rows={8} /></Card>;
  if (detail.error) return <Card><ErrorState error={detail.error} onRetry={detail.reload} /></Card>;
  const w = detail.data!.word;
  const ex = [w.example, w.easy_example, ...(w.contextual_examples ?? [])].filter((x): x is string => !!x);
  const audio = w.audio ?? {};
  return (
    <>
      <PageHeader title={w.headword} crumbs={[{ label: 'Overview', href: '/' }, { label: 'Vocabulary', href: '/vocabulary' }, { label: w.headword }]}
        actions={<>
          <Button variant="secondary" icon={<Pencil className="h-4 w-4" aria-hidden />} onClick={() => setEditing(true)}>Edit</Button>
          <ReviewActions kind="word" id={w.id} status={w.status} provenance={w.provenance} onDone={reload} />
        </>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card title="Meaning">
            <div className="space-y-4 text-sm">
              <Facts items={[['Definition', w.simple_definition], ['Easy meaning', w.easy_meaning], ['Detailed', w.detailed_definition],
                ['Usage notes', w.usage_notes]]} />
            </div>
          </Card>
          <Card title="Examples">
            {ex.length ? <ul className="space-y-2 text-sm">{ex.map((e, i) => <li key={i} className="rounded-lg bg-surface px-3 py-2 italic text-ink-2">“{e}”</li>)}</ul>
              : <p className="text-sm text-muted">No examples.</p>}
          </Card>
          <Card title="Related words">
            <Facts items={[['Synonyms', <List key="s" items={w.synonyms} />], ['Antonyms', <List key="a" items={w.antonyms} />],
              ['Collocations', <List key="c" items={w.collocations} />], ['Common mistakes', w.common_mistakes]]} />
          </Card>
          <Card title="History"><AuditList state={audit} /></Card>
        </div>
        <div className="space-y-6">
          <Card title="Status">
            <Facts items={[['Status', <StatusBadge key="st" status={w.status} />], ['Source', titleCase(w.provenance)],
              ['Level', w.cefr ?? '—'], ['Type', titleCase(w.entry_type && w.entry_type !== 'word' ? w.entry_type : w.part_of_speech)],
              ['Updated', dateTime(w.updated_at)], ['Created', dateTime(w.created_at)]]} />
          </Card>
          <Card title="Pronunciation">
            <Facts items={[['IPA (US)', w.phonetic_us], ['IPA (UK)', w.phonetic_uk], ['IPA', w.phonetic],
              ['Recordings', [audio.us_url && 'US', audio.uk_url && 'UK', audio.url && 'accent not stated'].filter(Boolean).join(', ') || 'None stored'],
              ['Generated voice', audio.tts_url ? 'Available (American English)' : 'Not generated']]} />
          </Card>
          <Card title="Publish checks"><GateList gate={detail.data!.readiness} /></Card>
        </div>
      </div>
      <EditWord open={editing} word={w} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />
    </>
  );
}

function EditWord({ open, word, onClose, onSaved }: { open: boolean; word: Word; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const defaults = Object.fromEntries(WORD_FORM_FIELDS.map((k) => [k, String((word as Record<string, unknown>)[k] ?? '')])) as Record<WordFormField, string>;
  const { register, handleSubmit, reset, formState: { isSubmitting } } = useForm<Record<WordFormField, string>>({ defaultValues: defaults });
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) { reset(defaults); setError(null); } }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async (values: Record<WordFormField, string>) => {
    const changes = wordChanges(word as Record<string, unknown>, values);
    if (!Object.keys(changes).length) { setError('Nothing changed.'); return; }
    try {
      await adminSend('PATCH', `vocabulary/${encodeURIComponent(word.id)}`, changes);
      toast.show('Saved.', 'success');
      onSaved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Saving failed.');
    }
  };

  return (
    <Dialog open={open} onClose={onClose} wide title={`Edit “${word.headword}”`}
      description="Only content fields. The backend validates the word; a published word must still pass the publish checks."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={isSubmitting} onClick={handleSubmit(submit)}>Save</Button></>}>
      {error ? <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-on-danger-soft">{error}</p> : null}
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={handleSubmit(submit)}>
        {WORD_FORM_FIELDS.map((k) => (
          <div key={k} className={['simple_definition', 'example', 'usage_notes', 'common_mistakes', 'easy_meaning', 'easy_example'].includes(k) ? 'sm:col-span-2' : ''}>
            <Field label={LABELS[k]} htmlFor={`f-${k}`}>
              {k === 'cefr' ? (
                <Select id={`f-${k}`} {...register(k)}><option value="">—</option>{LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}</Select>
              ) : ['simple_definition', 'usage_notes', 'common_mistakes', 'easy_meaning'].includes(k)
                ? <Textarea id={`f-${k}`} {...register(k)} maxLength={2000} />
                : <Input id={`f-${k}`} {...register(k)} maxLength={500} />}
            </Field>
          </div>
        ))}
      </form>
    </Dialog>
  );
}
