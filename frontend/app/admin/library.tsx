import React, { useEffect, useMemo, useState } from 'react';
import { View, Pressable, StyleSheet, TextInput } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { Input } from '@/src/components/Input';
import { SearchField } from '@/src/components/SearchField';
import { ApiError } from '@/src/api/client';
import { adminApi, type LibraryItem, type LibraryKind, type LibraryPreview, type LibraryStatus } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, StatusBadge, adminStyles } from '@/src/components/admin/AdminUI';
import { gateCodes, qualityText } from '@/src/utils/adminReview';
import { STATUS_LABEL, bulkBody, bulkSelectable, bulkSummary, editableJson, flagText, importSummary, parseEdit } from '@/src/utils/adminLibrary';
import { CEFR_LEVELS, mergeById, nextOffset } from '@/src/utils/library';
import { ScrollView } from '@/src/components/Scrollable';

const PAGE = 20;
const STATUSES: LibraryStatus[] = ['NOT_IMPORTED', 'REVIEW', 'PUBLISHED', 'ARCHIVED'];

/**
 * Owner / admin preview of the Real-world English and Easily Confused Words library, read from
 * the repository files with the stored status of each record. Import adds drafts as pending
 * review (never published); each record is then read, edited, published with "I reviewed this"
 * or rejected (archived with a reason). Learners see only published records.
 *
 * Second-edition (v2) drafts show their generation metadata and review flags, and can be filtered
 * by edition and flag. They are imported by the gated production workflow, not from here. Several
 * pending records can be rejected (with a reason) or published (after "I reviewed every selected
 * record") at once; the server applies the publish checks to each and never touches published rows.
 */
export default function AdminLibrary() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const [kind, setKind] = useState<LibraryKind>('scenarios');
  const [search, setSearch] = useState('');
  const [term, setTerm] = useState('');
  const [status, setStatus] = useState<LibraryStatus | null>(null);
  const [category, setCategory] = useState<string | null>(null);
  const [level, setLevel] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState<Record<string, string>>({});
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [edition, setEdition] = useState<'v1' | 'v2' | null>(null);
  const [flag, setFlag] = useState<string | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [bulkReason, setBulkReason] = useState('');
  const [bulkReviewed, setBulkReviewed] = useState(false);
  useEffect(() => { const t = setTimeout(() => setTerm(search), 300); return () => clearTimeout(t); }, [search]);
  // a new kind: its own categories, nothing open
  const switchKind = (k: LibraryKind) => { if (k !== kind) { setKind(k); setCategory(null); setOpen(null); setSelected([]); } };

  const list = useInfiniteQuery({
    queryKey: ['admin-library', kind, term.trim(), status, category, level, edition, flag],
    queryFn: ({ pageParam }) => adminApi.library(kind, { q: term, status, category, level, edition, flag, offset: pageParam, limit: PAGE }),
    initialPageParam: 0,
    getNextPageParam: (last: LibraryPreview, pages: LibraryPreview[]) => nextOffset(last, pages.map((p) => p.items)),
  });
  const pages = useMemo(() => list.data?.pages ?? [], [list.data]);
  const items = useMemo(() => mergeById(pages.map((p) => p.items)), [pages]);
  const first = pages[0];
  const detail = useQuery({ queryKey: ['admin-library-record', kind, open], enabled: !!open,
    queryFn: () => adminApi.libraryRecord(kind, open as string) });

  const run = async (key: string, fn: () => Promise<unknown>, ok: string | ((r: any) => string)) => {
    setBusy(true);
    try {
      const r = await fn();
      setMsg((m) => ({ ...m, [key]: typeof ok === 'function' ? ok(r) : ok }));
      await list.refetch();
      if (open) detail.refetch();
    } catch (e) {
      const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
      const text = e instanceof Error && e.message ? e.message : 'Failed';
      setMsg((m) => ({ ...m, [key]: codes.length ? `${text}: ${codes.map(qualityText).join('; ')}` : text }));
    } finally { setBusy(false); }
  };

  const publish = (x: LibraryItem) => (kind === 'scenarios'
    ? adminApi.publishScenario(x.id, !!reviewed[x.id]) : adminApi.publishComparison(x.id, !!reviewed[x.id]));
  const reject = (x: LibraryItem) => {
    const why = `rejected: ${(reason[x.id] ?? '').trim()}`;
    return kind === 'scenarios' ? adminApi.archiveScenarioWithReason(x.id, why) : adminApi.archiveComparison(x.id, why);
  };
  const saveEdit = (x: LibraryItem) => {
    const p = parseEdit(kind, edit[x.id] ?? '', detail.data?.stored);
    if (!p.ok) { setMsg((m) => ({ ...m, [x.id]: p.error })); return; }
    run(x.id, () => (kind === 'scenarios' ? adminApi.editScenario(x.id, p.changes) : adminApi.editComparison(x.id, p.changes)),
      `Saved: ${Object.keys(p.changes).join(', ')}`);
  };

  const bulk = (action: 'reject' | 'publish') => {
    const b = bulkBody(kind, selected, action, { reason: bulkReason, reviewed: bulkReviewed });
    if (!b.ok) { setMsg((m) => ({ ...m, bulk: b.error })); return; }
    run('bulk', () => adminApi.libraryBulk(b.body), (r) => bulkSummary(r)).then(() => { setSelected([]); setBulkReviewed(false); });
  };
  const toggle = (id: string) => setSelected((sel) => (sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id]));
  const selectable = bulkSelectable(items);

  const cats = Object.entries(first?.by_category ?? {});
  const flags = Object.entries(first?.by_flag ?? {});
  const d = detail.data;
  const rec = d?.stored ?? d?.draft;

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Content library" subtitle={first ? `${first.library_total} records · version ${first.version}` : 'Loading'} />
      <View style={rs.row}>
        <Chip label="Real-world English" selected={kind === 'scenarios'} onPress={() => switchKind('scenarios')} testID="library-kind-scenarios" />
        <Chip label="Confused words" selected={kind === 'comparisons'} onPress={() => switchKind('comparisons')} testID="library-kind-comparisons" />
      </View>
      {first ? (
        <AppText size={12} color={c.muted} testID="library-counts">
          {STATUSES.map((s) => `${STATUS_LABEL[s]}: ${first.by_status[s] ?? 0}`).join(' · ')}
        </AppText>
      ) : null}
      {first?.stored_error ? <AppText size={12} color={c.warning}>{`Stored rows: ${first.stored_error}. The preview still reads the files.`}</AppText> : null}
      <Pressable onPress={() => run('import', () => adminApi.importLibrary(kind), (r) => importSummary(r))} disabled={busy}
        style={rs.btn} testID="library-import" accessibilityRole="button">
        <AppText size={13} color={c.brand}>{`Import first-edition ${kind === 'scenarios' ? 'situations' : 'comparisons'} as pending review`}</AppText>
      </Pressable>
      <AppText size={11} color={c.muted}>Second-edition drafts are imported by the production import workflow (verified backup first).</AppText>
      {msg.import ? <AppText size={12} color={c.muted} accessibilityLiveRegion="polite" testID="library-import-result">{msg.import}</AppText> : null}

      <SearchField value={search} onChangeText={setSearch} placeholder="Search titles, words, expressions" testID="library-search" />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={rs.row}>
        <Chip label="Any status" selected={!status} onPress={() => setStatus(null)} />
        {STATUSES.map((s) => <Chip key={s} label={STATUS_LABEL[s]} selected={status === s} onPress={() => setStatus(status === s ? null : s)}
          testID={`library-status-${s}`} />)}
      </ScrollView>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={rs.row}>
        <Chip label="All categories" selected={!category} onPress={() => setCategory(null)} />
        {cats.map(([slug, n]) => <Chip key={slug} label={`${first?.category_names[slug] ?? slug} (${n})`} selected={category === slug}
          onPress={() => setCategory(category === slug ? null : slug)} testID={`library-category-${slug}`} />)}
      </ScrollView>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={rs.row}>
        <Chip label="All levels" selected={!level} onPress={() => setLevel(null)} />
        {CEFR_LEVELS.map((lv) => <Chip key={lv} label={lv} selected={level === lv} onPress={() => setLevel(level === lv ? null : lv)} />)}
      </ScrollView>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={rs.row}>
        <Chip label="Both editions" selected={!edition} onPress={() => setEdition(null)} />
        {(['v1', 'v2'] as const).map((e) => <Chip key={e} label={`${e === 'v1' ? 'First' : 'Second'} edition (${first?.by_edition?.[e] ?? 0})`}
          selected={edition === e} onPress={() => setEdition(edition === e ? null : e)} testID={`library-edition-${e}`} />)}
      </ScrollView>
      {flags.length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={rs.row}>
          <Chip label="Any check" selected={!flag} onPress={() => setFlag(null)} />
          {flags.map(([f, n]) => <Chip key={f} label={`${flagText(f)} (${n})`} selected={flag === f}
            onPress={() => setFlag(flag === f ? null : f)} testID={`library-flag-${f}`} />)}
        </ScrollView>
      ) : null}
      {first ? <AppText size={12} color={c.muted}>{`${first.total} match${first.total === 1 ? '' : 'es'}`}</AppText> : null}
      <Pressable onPress={() => { setSelecting(!selecting); setSelected([]); }} style={rs.btn} testID="library-select" accessibilityRole="button">
        <AppText size={13} color={c.brand}>{selecting ? 'Done selecting' : 'Select several pending records'}</AppText>
      </Pressable>
      {selecting ? (
        <Card padded style={{ gap: 6 }} testID="library-bulk">
          <AppText size={13} weight="medium">{`${selected.length} selected`}</AppText>
          <Pressable onPress={() => setSelected(selectable)} disabled={!selectable.length} testID="library-select-page">
            <AppText size={12} color={c.brand}>{`Select the ${selectable.length} pending records shown`}</AppText>
          </Pressable>
          <Input placeholder="Reason for rejecting the selected records" value={bulkReason} onChangeText={setBulkReason} />
          <Pressable onPress={() => bulk('reject')} disabled={busy || !selected.length || bulkReason.trim().length < 3}
            style={[rs.action, rs.outline]} testID="library-bulk-reject">
            <AppText size={13} weight="medium" color={c.error}>{`Reject ${selected.length} selected`}</AppText>
          </Pressable>
          <Pressable onPress={() => setBulkReviewed(!bulkReviewed)} style={rs.check} accessibilityRole="checkbox"
            accessibilityState={{ checked: bulkReviewed }} testID="library-bulk-reviewed">
            <Icon name={bulkReviewed ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
            <AppText size={13} style={{ flex: 1 }}>I reviewed every selected record: natural English, correct answers and explanations</AppText>
          </Pressable>
          <Pressable onPress={() => bulk('publish')} disabled={busy || !selected.length || !bulkReviewed}
            style={[rs.action, { backgroundColor: bulkReviewed && selected.length ? c.brand : c.border }]} testID="library-bulk-publish">
            <AppText size={13} weight="medium" color={c.onBrand}>{`Publish ${selected.length} selected`}</AppText>
          </Pressable>
          {msg.bulk ? <AppText size={12} color={c.muted} accessibilityLiveRegion="polite" testID="library-bulk-result">{msg.bulk}</AppText> : null}
        </Card>
      ) : null}

      {list.isLoading ? <Loading /> : list.isError ? (
        <AppText size={13} color={c.muted}>The library could not load. Pull to retry.</AppText>
      ) : items.map((x) => (
        <Card key={x.id} padded style={{ gap: 8 }} testID={`library-item-${x.id}`}>
          <Pressable onPress={() => { setOpen(open === x.id ? null : x.id); }} style={rs.head} accessibilityRole="button">
            {selecting && x.status === 'REVIEW' ? (
              <Pressable onPress={() => toggle(x.id)} accessibilityRole="checkbox" accessibilityState={{ checked: selected.includes(x.id) }}
                testID={`library-pick-${x.id}`} hitSlop={8}>
                <Icon name={selected.includes(x.id) ? 'checkbox-marked' : 'checkbox-blank-outline'} size={22} color={c.brand} />
              </Pressable>
            ) : null}
            <View style={{ flex: 1 }}>
              <AppText weight="semibold" size={15}>{x.title}</AppText>
              <AppText size={12} color={c.muted}>{`${x.level} · ${x.category_name} · ${x.batch}`}</AppText>
            </View>
            <StatusBadge status={STATUS_LABEL[x.status] ?? x.status} />
            <Icon name={open === x.id ? 'chevron-up' : 'chevron-down'} size={20} color={c.muted} />
          </Pressable>
          <View style={rs.tags}>
            {x.needs_migration ? <Tag label="Needs migration 026 to import" tone="warn" /> : null}
            {x.edited_since_import ? <Tag label="Edited since import" tone="brand" /> : null}
            {x.problems.map((p) => <Tag key={p} label={p} tone="warn" />)}
            {(x.flags ?? []).map((f) => <Tag key={f} label={flagText(f)} tone="warn" />)}
          </View>
          {x.meta ? (
            <AppText size={11} color={c.muted} testID={`library-meta-${x.id}`}>
              {`AI draft · ${x.meta.model ?? 'model unknown'} · ${(x.meta.generated_at ?? '').slice(0, 10)} · ${x.meta.dataset_version ?? ''}`}
            </AppText>
          ) : null}
          {open === x.id ? (detail.isLoading || !d ? <Loading /> : (
            <View style={{ gap: 6 }}>
              <RecordBody kind={kind} rec={rec} />
              {d.readiness.blocking.map((b) => <Tag key={b.code} label={`Blocks: ${qualityText(b.code)}`} tone="warn" />)}
              {!d.stored ? (
                <AppText size={12} color={c.muted}>Not imported yet: this is the repository draft. Import it to review, edit and publish.</AppText>
              ) : (
                <>
                  <AppText size={12} color={c.muted}>Edit (JSON, editable fields only)</AppText>
                  <TextInput multiline value={edit[x.id] ?? editableJson(kind, d.stored)} onChangeText={(v) => setEdit((e) => ({ ...e, [x.id]: v }))}
                    style={[rs.json, { color: c.onSurface, borderColor: c.border }]} autoCapitalize="none" autoCorrect={false}
                    accessibilityLabel="Edit record JSON" testID={`library-edit-${x.id}`} />
                  <Pressable onPress={() => saveEdit(x)} disabled={busy || edit[x.id] === undefined} style={[rs.action, rs.outlineBrand]}
                    testID={`library-save-${x.id}`}>
                    <AppText size={13} weight="medium" color={c.brand}>Save edit</AppText>
                  </Pressable>
                  {x.status !== 'PUBLISHED' && x.status !== 'ARCHIVED' ? (
                    <>
                      <Pressable onPress={() => setReviewed((r) => ({ ...r, [x.id]: !r[x.id] }))} style={rs.check}
                        accessibilityRole="checkbox" accessibilityState={{ checked: !!reviewed[x.id] }} testID={`library-reviewed-${x.id}`}>
                        <Icon name={reviewed[x.id] ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
                        <AppText size={13} style={{ flex: 1 }}>I reviewed this: natural English, correct answers and explanations</AppText>
                      </Pressable>
                      <Pressable onPress={() => run(x.id, () => publish(x), 'Published')} disabled={busy || !reviewed[x.id]}
                        style={[rs.action, { backgroundColor: reviewed[x.id] ? c.brand : c.border }]} testID={`library-publish-${x.id}`}>
                        <AppText size={13} weight="medium" color={c.onBrand}>Approve and publish</AppText>
                      </Pressable>
                    </>
                  ) : null}
                  {x.status !== 'ARCHIVED' ? (
                    <View style={{ gap: 6 }}>
                      <Input placeholder="Reason for rejecting" value={reason[x.id] ?? ''} onChangeText={(v) => setReason((r) => ({ ...r, [x.id]: v }))} />
                      <Pressable onPress={() => run(x.id, () => reject(x), 'Rejected (archived)')} disabled={busy || !(reason[x.id] ?? '').trim()}
                        style={[rs.action, rs.outline]} testID={`library-reject-${x.id}`}>
                        <AppText size={13} weight="medium" color={c.error}>Reject</AppText>
                      </Pressable>
                    </View>
                  ) : null}
                </>
              )}
            </View>
          )) : null}
          {msg[x.id] ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg[x.id]}</AppText> : null}
        </Card>
      ))}
      {list.hasNextPage ? (
        <Pressable onPress={() => list.fetchNextPage()} disabled={list.isFetchingNextPage} style={rs.btn} testID="library-more">
          <AppText size={13} color={c.brand}>{list.isFetchingNextPage ? 'Loading…' : 'Load more'}</AppText>
        </Pressable>
      ) : null}
    </ScrollView>
  );
}

function RecordBody({ kind, rec }: { kind: LibraryKind; rec: Record<string, any> | undefined }) {
  const { colors: c } = useTheme();
  if (!rec) return null;
  const qs: { prompt: string; options: string[]; answer: number; explanation: string }[] = rec.questions ?? [];
  return (
    <View style={{ gap: 4 }}>
      {kind === 'scenarios' ? (
        <>
          <AppText size={13}>{rec.objective}</AppText>
          <AppText size={12} color={c.onSurfaceTertiary}>{rec.context}</AppText>
          {(rec.dialogue ?? []).map((l: { speaker: string; text: string }, i: number) => (
            <AppText key={i} size={12}>{`${l.speaker}: ${l.text}`}</AppText>
          ))}
          <AppText size={12} color={c.muted}>{`Expressions: ${(rec.key_expressions ?? []).join(', ')}`}</AppText>
        </>
      ) : (
        <>
          <AppText size={13}>{rec.summary}</AppText>
          {(rec.items ?? []).map((it: { headword: string; part_of_speech?: string; meaning: string; examples?: string[]; example: string }) => (
            <AppText key={it.headword} size={12} color={c.onSurfaceTertiary}>
              {`${it.headword}${it.part_of_speech ? ` (${it.part_of_speech})` : ''}: ${it.meaning} — ${(it.examples ?? [it.example]).map((e) => `“${e}”`).join(' ')}`}
            </AppText>
          ))}
          {(rec.typical_errors ?? []).map((e: { wrong: string; right: string }) => (
            <AppText key={e.wrong} size={12} color={c.muted}>{`✗ ${e.wrong}  ✓ ${e.right}`}</AppText>
          ))}
        </>
      )}
      {qs.map((q, i) => (
        <AppText key={i} size={12} color={c.muted}>{`${i + 1}. ${q.prompt} → ${q.options[q.answer]} (${q.explanation})`}</AppText>
      ))}
      {(rec.regional_notes ?? []).map((r: { variant: string; note: string }) => (
        <AppText key={r.variant + r.note} size={12} color={c.muted}>{`${r.variant}: ${r.note}`}</AppText>
      ))}
    </View>
  );
}

const rs = StyleSheet.create({
  row: { flexDirection: 'row', gap: 8, paddingVertical: 4 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tags: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  btn: { paddingHorizontal: 12, paddingVertical: 10, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', alignSelf: 'flex-start' },
  check: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  action: { alignItems: 'center', justifyContent: 'center', height: 44, borderRadius: 10 },
  outline: { backgroundColor: 'transparent', borderWidth: 1, borderColor: 'rgba(181,77,77,0.55)' },
  outlineBrand: { backgroundColor: 'transparent', borderWidth: 1, borderColor: 'rgba(135,146,165,0.55)' },
  json: { minHeight: 180, maxHeight: 360, borderWidth: 1, borderRadius: 8, padding: 8, fontFamily: 'monospace', fontSize: 12,
    textAlignVertical: 'top' },
});
