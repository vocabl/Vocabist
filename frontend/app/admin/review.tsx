import React, { useState } from 'react';
import { View, Pressable, StyleSheet } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Input } from '@/src/components/Input';
import { Icon } from '@/src/components/Icon';
import { ApiError } from '@/src/api/client';
import { adminApi, ReviewWord } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, StatusBadge, adminStyles } from '@/src/components/admin/AdminUI';
import {
  ENTRY_TYPES, PROVENANCES, QUALITY_FILTERS, batchLabel, blockingAfterReview, editChanges, formatList, gateCodes,
  importSummary, qualityText, type ContentBatch, type EditDraft,
} from '@/src/utils/adminReview';
import { ScrollView } from '@/src/components/Scrollable';

const FIELD_BUTTONS: { field: string; label: string }[] = [
  { field: 'definition', label: 'Definition' },
  { field: 'examples', label: 'Example' },
  { field: 'synonyms', label: 'Synonyms' },
  { field: 'antonyms', label: 'Antonyms' },
  { field: 'cefr', label: 'CEFR' },
  { field: 'word_family', label: 'Word family' },
  { field: 'memory_hook', label: 'Memory hook' },
  { field: 'common_mistake', label: 'Mistake' },
];
const CEFR = ['', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
const POS = ['', 'noun', 'verb', 'adjective', 'adverb', 'phrasal verb', 'idiom', 'expression'];
const REGISTERS = ['', 'neutral', 'formal', 'informal', 'technical'];

const draftOf = (w: ReviewWord): EditDraft => ({
  simple_definition: w.simple_definition ?? '', example: w.example ?? '',
  collocations: formatList(w.collocations), grammar_patterns: formatList(w.grammar_patterns), register: w.register ?? '',
});

function omit<T>(o: Record<string, T>, key: string): Record<string, T> {
  const out = { ...o };
  delete out[key];
  return out;
}

function Chips({ values, value, onChange, testPrefix }: { values: string[]; value: string; onChange: (v: string) => void; testPrefix: string }) {
  const { colors: c } = useTheme();
  return (
    <View style={rStyles.tags}>
      {values.map((v) => (
        <Pressable key={v || 'all'} onPress={() => onChange(v)} testID={`${testPrefix}-${v || 'all'}`}
          accessibilityRole="button" accessibilityState={{ selected: value === v }}
          style={[rStyles.chip, value === v && { borderColor: c.brand, backgroundColor: c.brand + '14' }]}>
          <AppText size={12} color={value === v ? c.brand : c.onSurfaceTertiary}>{v || 'All'}</AppText>
        </Pressable>
      ))}
    </View>
  );
}

export default function AdminReview() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [cefr, setCefr] = useState('');
  const [pos, setPos] = useState('');
  const [entryType, setEntryType] = useState('');
  const [provenance, setProvenance] = useState('');
  const [quality, setQuality] = useState('');
  const [showBatches, setShowBatches] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [editing, setEditing] = useState<Record<string, EditDraft>>({});

  const q = useQuery({
    queryKey: ['admin-review', search, cefr, pos, entryType, provenance, quality],
    queryFn: () => adminApi.reviewQueue({ search, cefr, part_of_speech: pos, entry_type: entryType, provenance, quality }),
  });
  const words = q.data?.words ?? [];
  const batchesQ = useQuery({ queryKey: ['admin-content-batches'], enabled: showBatches, queryFn: adminApi.contentBatches });


  const fail = (id: string, e: unknown, fallback: string) => {
    const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
    const text = e instanceof Error && e.message ? e.message : fallback;
    setMsg((m) => ({ ...m, [id]: codes.length ? `${text}: ${codes.map(qualityText).join('; ')}` : text }));
  };

  const importBatch = async (b: ContentBatch) => {
    setBusy('batch:' + b.name);
    try {
      const r = b.kind === 'articles' ? await adminApi.importArticleBatch()
        : b.kind === 'scenarios' ? await adminApi.importScenarioBatch()
          : await adminApi.importWordBatch(b.name);
      setMsg((m) => ({ ...m, import: `${b.name}: ${importSummary(r)}` }));
      await q.refetch();
    } catch (e) { fail('import', e, 'Import failed'); }
    finally { setBusy(null); }
  };

  const importExpressions = async () => {
    setBusy('import');
    try {
      const r = await adminApi.importExpressions();
      setMsg((m) => ({ ...m, import: `Added ${r.created.length} for review; ${r.exists.length} already present` }));
      await q.refetch();
    } catch (e) { fail('import', e, 'Import failed'); }
    finally { setBusy(null); }
  };

  const act = async (id: string, fn: () => Promise<unknown>, okMsg: string) => {
    setBusy(id);
    try { await fn(); setMsg((m) => ({ ...m, [id]: okMsg })); await q.refetch(); }
    catch (e) { fail(id, e, 'Failed'); }
    finally { setBusy(null); }
  };

  const regen = async (id: string, field: string) => {
    setBusy(id + ':' + field);
    try { await adminApi.regenerate(id, field); setMsg((m) => ({ ...m, [id]: `Regenerated ${field}. Check it before publishing.` })); await q.refetch(); }
    catch (e) { fail(id, e, 'Regeneration failed'); }
    finally { setBusy(null); }
  };

  const saveEdit = async (w: ReviewWord) => {
    const d = editing[w.id];
    if (!d) return;
    const changes = editChanges(w, d);
    if (!Object.keys(changes).length) { setEditing((e) => omit(e, w.id)); return; }
    await act(w.id, async () => {
      await adminApi.editWord(w.id, changes as Partial<ReviewWord>);
      setEditing((e) => omit(e, w.id));
    }, `Saved: ${Object.keys(changes).join(', ')}`);
  };

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Review Queue" subtitle={`${q.data?.total ?? 0} words awaiting review`} />
      <Input icon="magnify" placeholder="Search headword" value={search} onChangeText={setSearch} testID="review-search" />
      <Pressable onPress={importExpressions} disabled={!!busy} style={rStyles.fieldBtn} testID="import-expressions">
        <AppText size={12} color={c.brand}>Import curated phrasal verbs & expressions (as REVIEW)</AppText>
      </Pressable>
      <Pressable onPress={() => setShowBatches((s) => !s)} style={rStyles.fieldBtn} testID="toggle-batches"
        accessibilityRole="button" accessibilityState={{ expanded: showBatches }}>
        <AppText size={12} color={c.brand}>{showBatches ? 'Hide content batches' : 'Import Phase 7 content batches…'}</AppText>
      </Pressable>
      {showBatches ? (
        <Card padded style={{ gap: 8 }} testID="content-batches">
          <AppText size={12} color={c.muted}>
            AI-assisted drafts stored in the repository. Each import adds missing items as REVIEW with provenance
            AI_GENERATED. Existing items are never changed and nothing is published: each item needs your review.
          </AppText>
          {batchesQ.isLoading ? <Loading /> : (batchesQ.data?.batches ?? []).map((b) => (
            <Pressable key={b.name} onPress={() => importBatch(b)} disabled={!!busy} style={rStyles.fieldBtn}
              accessibilityRole="button" testID={`import-batch-${b.name}`}>
              <AppText size={12} color={c.brand}>{busy === 'batch:' + b.name ? 'Importing…' : `Import ${batchLabel(b)}`}</AppText>
            </Pressable>
          ))}
          {batchesQ.isError ? <AppText size={12} color={c.error}>Could not load the batch list.</AppText> : null}
        </Card>
      ) : null}
      {msg.import ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg.import}</AppText> : null}
      <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Level</AppText>
      <Chips values={CEFR} value={cefr} onChange={setCefr} testPrefix="review-cefr" />
      <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Part of speech</AppText>
      <Chips values={POS} value={pos} onChange={setPos} testPrefix="review-pos" />
      <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Content type</AppText>
      <Chips values={ENTRY_TYPES} value={entryType} onChange={setEntryType} testPrefix="review-type" />
      <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Source</AppText>
      <Chips values={PROVENANCES} value={provenance} onChange={setProvenance} testPrefix="review-provenance" />
      <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Quality issue</AppText>
      <Chips values={QUALITY_FILTERS} value={quality} onChange={setQuality} testPrefix="review-quality" />
      {q.data?.scan_complete === false ? (
        <AppText size={11} color={c.muted}>{`Type and quality filters looked at the newest ${q.data.scanned} words only.`}</AppText>
      ) : null}
      <AppText size={12} color={c.muted}>
        Publishing runs the same quality checks every time. Ticking “I reviewed this word” records that you checked
        AI-written content; it does not skip any other check.
      </AppText>

      {q.isLoading ? <Loading /> : words.length === 0 ? (
        <View style={rStyles.empty}>
          <Icon name="check-circle-outline" size={28} color={c.success} />
          <AppText size={13} color={c.muted} style={{ marginTop: 8, textAlign: 'center' }}>
            Nothing matches. AI-generated words land here before publishing.
          </AppText>
        </View>
      ) : words.map((w: ReviewWord) => {
        const isReviewed = !!reviewed[w.id];
        const blocking = blockingAfterReview(w.quality?.blocking, isReviewed);
        const draft = editing[w.id];
        return (
          <Card key={w.id} padded style={{ gap: 8 }} testID={`review-${w.id}`}>
            <Pressable onPress={() => setOpen(open === w.id ? null : w.id)} style={rStyles.head}>
              <View style={{ flex: 1 }}>
                <AppText weight="semibold" size={16}>{w.headword}</AppText>
                <AppText size={12} color={c.muted}>{w.part_of_speech || '—'} · {w.cefr || 'no CEFR'}{w.provenance ? ` · ${w.provenance}` : ''}</AppText>
              </View>
              <StatusBadge status={w.status || 'REVIEW'} />
              <Icon name={open === w.id ? 'chevron-up' : 'chevron-down'} size={20} color={c.muted} />
            </Pressable>

            {w.simple_definition ? <AppText size={13} color={c.onSurfaceTertiary}>{w.simple_definition}</AppText> : null}
            {w.quality && (w.quality.blocking.length || w.quality.warnings.length) ? (
              <View style={rStyles.tags} testID={`quality-${w.id}`}>
                {w.quality.blocking.map((code) => <Tag key={'b' + code} label={`Blocks: ${qualityText(code)}`} tone="warn" />)}
                {w.quality.warnings.map((code) => <Tag key={'w' + code} label={qualityText(code)} />)}
              </View>
            ) : null}

            {open === w.id && (
              <View style={{ gap: 10 }}>
                {draft ? (
                  <View style={{ gap: 8 }} testID={`edit-${w.id}`}>
                    <Input label="Simple definition" value={draft.simple_definition} multiline
                      onChangeText={(v) => setEditing((e) => ({ ...e, [w.id]: { ...draft, simple_definition: v } }))} />
                    <Input label="Example sentence" value={draft.example} multiline
                      onChangeText={(v) => setEditing((e) => ({ ...e, [w.id]: { ...draft, example: v } }))} />
                    <Input label="Word partners (one per line, must contain the word)" value={draft.collocations} multiline
                      onChangeText={(v) => setEditing((e) => ({ ...e, [w.id]: { ...draft, collocations: v } }))} />
                    <Input label="Grammar patterns (one per line)" value={draft.grammar_patterns} multiline
                      onChangeText={(v) => setEditing((e) => ({ ...e, [w.id]: { ...draft, grammar_patterns: v } }))} />
                    <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Style (register)</AppText>
                    <Chips values={REGISTERS} value={draft.register} testPrefix={`register-${w.id}`}
                      onChange={(v) => setEditing((e) => ({ ...e, [w.id]: { ...draft, register: v } }))} />
                    <View style={rStyles.actions}>
                      <Pressable onPress={() => saveEdit(w)} disabled={!!busy} style={[rStyles.actionBtn, { backgroundColor: c.brand }]} testID={`save-${w.id}`}>
                        <AppText size={13} weight="medium" color={c.onBrand}>Save changes</AppText>
                      </Pressable>
                      <Pressable onPress={() => setEditing((e) => omit(e, w.id))} style={[rStyles.actionBtn, rStyles.reject]}>
                        <AppText size={13} weight="medium" color={c.onSurfaceTertiary}>Cancel</AppText>
                      </Pressable>
                    </View>
                  </View>
                ) : (
                  <>
                    {w.example ? <AppText size={12} color={c.muted} style={{ fontStyle: 'italic' }}>“{w.example}”</AppText> : null}
                    {w.collocations?.length ? <AppText size={12} color={c.muted}>Partners: {w.collocations.join(' · ')}</AppText> : null}
                    {(w.synonyms?.length || w.antonyms?.length) ? (
                      <View style={rStyles.tags}>
                        {w.synonyms?.map((s) => <Tag key={'s' + s} label={s} tone="brand" />)}
                        {w.antonyms?.map((a) => <Tag key={'a' + a} label={`≠ ${a}`} tone="warn" />)}
                      </View>
                    ) : null}
                    {w.mnemonic ? <AppText size={12} color={c.muted}>Hook: {w.mnemonic}</AppText> : null}
                    {w.common_mistakes ? <AppText size={12} color={c.muted}>Mistake: {w.common_mistakes}</AppText> : null}
                    <View style={rStyles.tags}>
                      <Pressable onPress={() => setEditing((e) => ({ ...e, [w.id]: draftOf(w) }))} style={rStyles.fieldBtn} testID={`edit-open-${w.id}`}>
                        <AppText size={12} color={c.brand}>Edit content</AppText>
                      </Pressable>
                      <Pressable onPress={() => router.push(`/admin/prereview?kind=word&id=${encodeURIComponent(w.id)}` as Href)}
                        style={rStyles.fieldBtn} testID={`prereview-open-${w.id}`}>
                        <AppText size={12} color={c.brand}>NVIDIA pre-review</AppText>
                      </Pressable>
                    </View>
                  </>
                )}

                <AppText size={12} weight="medium" color={c.onSurfaceTertiary}>Regenerate field (AI; check the result)</AppText>
                <View style={rStyles.tags}>
                  {FIELD_BUTTONS.map((f) => (
                    <Pressable key={f.field} onPress={() => regen(w.id, f.field)} disabled={!!busy} style={rStyles.fieldBtn} testID={`regen-${w.id}-${f.field}`}>
                      <AppText size={11} color={c.brand}>{busy === w.id + ':' + f.field ? '…' : f.label}</AppText>
                    </Pressable>
                  ))}
                </View>

                <Pressable onPress={() => setReviewed((r) => ({ ...r, [w.id]: !isReviewed }))} style={rStyles.check}
                  accessibilityRole="checkbox" accessibilityState={{ checked: isReviewed }} testID={`reviewed-${w.id}`}>
                  <Icon name={isReviewed ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={isReviewed ? c.brand : c.muted} />
                  <AppText size={13} style={{ flex: 1 }}>I reviewed this word: meaning, example, relations and level are correct</AppText>
                </Pressable>
                {blocking.length ? (
                  <AppText size={12} color={c.error}>Cannot publish yet: {blocking.map(qualityText).join('; ')}</AppText>
                ) : null}

                <View style={rStyles.actions}>
                  <Pressable onPress={() => act(w.id, () => adminApi.publishReviewed(w.id, isReviewed), 'Published')}
                    disabled={!!busy || blocking.length > 0 || !!draft}
                    style={[rStyles.actionBtn, { backgroundColor: c.brand, opacity: blocking.length || draft ? 0.4 : 1 }]} testID={`publish-${w.id}`}>
                    <Icon name="check" size={16} color={c.onBrand} />
                    <AppText size={13} weight="medium" color={c.onBrand}>Publish</AppText>
                  </Pressable>
                  <Pressable onPress={() => act(w.id, () => adminApi.reject(w.id), 'Rejected')} disabled={!!busy} style={[rStyles.actionBtn, rStyles.reject]} testID={`reject-${w.id}`}>
                    <Icon name="close" size={16} color={c.error} />
                    <AppText size={13} weight="medium" color={c.error}>Reject</AppText>
                  </Pressable>
                </View>
              </View>
            )}
            {msg[w.id] ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg[w.id]}</AppText> : null}
          </Card>
        );
      })}
    </ScrollView>
  );
}

const rStyles = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tags: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 14, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', minHeight: 32, justifyContent: 'center' },
  fieldBtn: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', backgroundColor: 'rgba(135,146,165,0.16)', alignSelf: 'flex-start' },
  check: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  actions: { flexDirection: 'row', gap: 8, marginTop: 4 },
  actionBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, height: 44, borderRadius: 10 },
  reject: { backgroundColor: 'transparent', borderWidth: 1, borderColor: 'rgba(181,77,77,0.55)' },
  empty: { alignItems: 'center', paddingVertical: 40 },
});
