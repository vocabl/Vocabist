import React, { useState } from 'react';
import { View, Pressable, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useRouter, type Href } from 'expo-router';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { Input } from '@/src/components/Input';
import { ScrollView } from '@/src/components/Scrollable';
import { useDebouncedValue } from '@/src/hooks/useDebouncedValue';
import { ApiError } from '@/src/api/client';
import { adminApi, type ContentV2Kind, type LibraryStatus } from '@/src/api/admin';
import { AdminHeader, Loading, StatusBadge, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { auditLine, gateCodes, qualityText, reasonReady, reviewErrorText } from '@/src/utils/adminReview';
import {
  COLLECTION_NAMES, FLAG_NAMES, STATUS_NAMES, V2_KINDS, V2_STATUSES, bulkReady, bulkSummary, facetChips, metaLines, selectable,
  wordReviewLines,
} from '@/src/utils/adminContentV2';

const PAGE = 20;

/**
 * Listening exercises, Listen and Repeat drills and the word collections (migration 030).
 * Shows the dataset next to what is stored: status, generation details, validation flags, the
 * learner preview and the audit trail. Publishing runs the server gate and needs "I reviewed
 * this"; rejecting needs a reason. Bulk actions change only rows awaiting review and need the
 * selection count typed in. Words are published from the Review Queue (vocabulary review).
 * Nothing here imports, generates audio or runs a production job.
 */
export default function AdminContentV2() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const [kind, setKind] = useState<ContentV2Kind>('listening');
  const [status, setStatus] = useState<LibraryStatus | null>(null);
  const [group, setGroup] = useState<string | null>(null);
  const [collection, setCollection] = useState<string | null>(null);
  const [level, setLevel] = useState<string | null>(null);
  const [flag, setFlag] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [bulkAction, setBulkAction] = useState<'publish' | 'reject'>('reject');
  const [typed, setTyped] = useState('');
  const [bulkReason, setBulkReason] = useState('');
  const [bulkReviewed, setBulkReviewed] = useState(false);

  const debouncedSearch = useDebouncedValue(search, 300);
  const f = { q: debouncedSearch, status, group, collection, level, flag, offset, limit: PAGE };
  const q = useQuery({
    queryKey: ['admin-content-v2', kind, f],
    queryFn: ({ signal }) => adminApi.contentV2(kind, f, signal),
  });
  const detailQ = useQuery({ queryKey: ['admin-content-v2-item', kind, open], enabled: !!open,
    queryFn: () => adminApi.contentV2Item(kind, open as string) });
  const data = q.data;
  const items = data?.items ?? [];
  const words = kind === 'words';

  const reset = (next: Partial<{ kind: ContentV2Kind }> = {}) => {
    if (next.kind) { setKind(next.kind); setGroup(null); setCollection(null); setLevel(null); setFlag(null); }
    setOffset(0); setOpen(null); setPicked([]); setTyped('');
  };

  const run = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { const r = await fn(); setMsg((m) => ({ ...m, [key]: typeof r === 'string' ? r : ok })); await q.refetch(); if (open) detailQ.refetch(); }
    catch (e) {
      const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
      const text = reviewErrorText(e instanceof ApiError ? e.status : undefined, e instanceof Error ? e.message : undefined);
      if (e instanceof ApiError && e.status === 409) { void q.refetch(); if (open) void detailQ.refetch(); }
      setMsg((m) => ({ ...m, [key]: codes.length ? `${text}: ${codes.map(qualityText).join('; ')}` : text }));
    } finally { setBusy(false); }
  };

  const bulk = () => run('bulk', async () => {
    const r = await adminApi.contentV2Bulk(kind, { ids: picked, action: bulkAction, confirm: Number(typed),
      ...(bulkAction === 'reject' ? { reason: bulkReason } : { reviewed: true }) });
    setPicked([]); setTyped(''); setBulkReviewed(false);
    return bulkSummary(r);
  }, 'Done');

  const d = detailQ.data;
  const preview = d?.learner_preview;

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Listening, drills and collections"
        subtitle={data ? `${data.library_total} in the dataset · ${data.by_status?.REVIEW ?? 0} awaiting review` : undefined} />
      <View style={rs.chips}>
        {V2_KINDS.map((k) => (
          <Chip key={k.kind} label={k.label} selected={kind === k.kind} onPress={() => reset({ kind: k.kind })} testID={`v2-kind-${k.kind}`} />
        ))}
      </View>
      <Input placeholder="Search titles or an exact id" value={search} onChangeText={(v) => { setSearch(v); reset(); }} testID="v2-search" />
      <View style={rs.chips}>
        <Chip label="Any status" selected={!status} onPress={() => { setStatus(null); reset(); }} testID="v2-status-all" />
        {V2_STATUSES.map((s) => (
          <Chip key={s} label={`${STATUS_NAMES[s]}${data?.by_status?.[s] ? ` (${data.by_status[s]})` : ''}`} selected={status === s}
            onPress={() => { setStatus(status === s ? null : s); reset(); }} testID={`v2-status-${s}`} />
        ))}
      </View>
      <View style={rs.chips}>
        {(words ? facetChips(data?.by_collection, COLLECTION_NAMES) : facetChips(data?.by_group, data?.group_names)).map((g) => {
          const sel = words ? collection === g.slug : group === g.slug;
          return (
            <Chip key={g.slug} label={`${g.name} (${g.count})`} selected={sel} testID={`v2-group-${g.slug}`}
              onPress={() => { if (words) setCollection(sel ? null : g.slug); else setGroup(sel ? null : g.slug); reset(); }} />
          );
        })}
      </View>
      <View style={rs.chips}>
        <Chip label="Any level" selected={!level} onPress={() => { setLevel(null); reset(); }} testID="v2-level-all" />
        {facetChips(data?.by_level).map((l) => (
          <Chip key={l.slug} label={`${l.slug} (${l.count})`} selected={level === l.slug} testID={`v2-level-${l.slug}`}
            onPress={() => { setLevel(level === l.slug ? null : l.slug); reset(); }} />
        ))}
      </View>
      {facetChips(data?.by_flag, FLAG_NAMES).length ? (
        <View style={rs.chips}>
          <Chip label="Any flag" selected={!flag} onPress={() => { setFlag(null); reset(); }} testID="v2-flag-all" />
          {facetChips(data?.by_flag, FLAG_NAMES).map((fl) => (
            <Chip key={fl.slug} label={`${fl.name} (${fl.count})`} selected={flag === fl.slug} testID={`v2-flag-${fl.slug}`}
              onPress={() => { setFlag(flag === fl.slug ? null : fl.slug); reset(); }} />
          ))}
        </View>
      ) : null}
      {words ? (
        <Pressable onPress={() => router.push('/admin/review' as Href)} style={rs.btn} testID="v2-words-review">
          <AppText size={13} color={c.brand}>Words are published from the Review Queue</AppText>
        </Pressable>
      ) : null}
      {data && !data.storage ? (
        <AppText size={12} color={c.muted} testID="v2-no-storage">
          Stored rows need migration 030 on this server. Until then every item shows as not imported.
        </AppText>
      ) : null}

      {!words && picked.length ? (
        <Card padded style={{ gap: 8 }} testID="v2-bulk">
          <AppText weight="medium" size={14}>{`${picked.length} selected`}</AppText>
          <View style={rs.chips}>
            <Chip label="Reject" selected={bulkAction === 'reject'} onPress={() => setBulkAction('reject')} testID="v2-bulk-reject" />
            <Chip label="Publish" selected={bulkAction === 'publish'} onPress={() => setBulkAction('publish')} testID="v2-bulk-publish" />
          </View>
          {bulkAction === 'reject' ? (
            <Input placeholder="Reason (required)" value={bulkReason} onChangeText={setBulkReason} testID="v2-bulk-reason" />
          ) : (
            <Pressable onPress={() => setBulkReviewed((v) => !v)} style={rs.check} accessibilityRole="checkbox"
              accessibilityState={{ checked: bulkReviewed }} testID="v2-bulk-reviewed">
              <Icon name={bulkReviewed ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
              <AppText size={13} style={{ flex: 1 }}>I reviewed every selected item</AppText>
            </Pressable>
          )}
          <Input placeholder={`Type ${picked.length} to confirm`} value={typed} onChangeText={setTyped} keyboardType="number-pad" testID="v2-bulk-count" />
          <Pressable onPress={bulk} disabled={busy || !bulkReady(picked.length, typed, bulkAction, bulkReason, bulkReviewed)}
            style={[rs.action, { backgroundColor: c.brand, opacity: bulkReady(picked.length, typed, bulkAction, bulkReason, bulkReviewed) ? 1 : 0.5 }]}
            testID="v2-bulk-send">
            <AppText size={13} weight="medium" color={c.onBrand}>{bulkAction === 'reject' ? 'Reject selected' : 'Publish selected'}</AppText>
          </Pressable>
        </Card>
      ) : null}
      {msg.bulk ? <AppText size={12} color={c.muted} accessibilityLiveRegion="polite" testID="v2-bulk-result">{msg.bulk}</AppText> : null}

      {q.isLoading ? <Loading /> : q.isError ? (
        <AppText size={13} color={c.muted}>The content list could not load.</AppText>
      ) : (
        <>
          <AppText size={12} color={c.muted} testID="v2-count">{`${data?.total ?? 0} match · showing ${offset + 1}-${offset + items.length}`}</AppText>
          {items.map((x) => {
            const isOpen = open === x.id;
            const sel = picked.includes(x.id);
            return (
              <Card key={x.id} padded style={{ gap: 8 }} testID={`v2-item-${x.id}`}>
                <View style={rs.head}>
                  {!words && selectable(x.status) ? (
                    <Pressable onPress={() => setPicked((p) => (sel ? p.filter((i) => i !== x.id) : [...p, x.id]))} hitSlop={8}
                      accessibilityRole="checkbox" accessibilityState={{ checked: sel }} testID={`v2-pick-${x.id}`}>
                      <Icon name={sel ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
                    </Pressable>
                  ) : null}
                  <Pressable onPress={() => setOpen(isOpen ? null : x.id)} style={[rs.head, { flex: 1 }]} testID={`v2-open-${x.id}`}>
                    <View style={{ flex: 1 }}>
                      <AppText weight="semibold" size={14} numberOfLines={2}>{x.title}</AppText>
                      <AppText size={12} color={c.muted}>
                        {[x.level, words ? COLLECTION_NAMES[x.collection ?? ''] : data?.group_names?.[x.group ?? ''] ?? x.group,
                          x.reviewed_by ? `reviewed by ${x.reviewed_by}` : null].filter(Boolean).join(' · ')}
                      </AppText>
                    </View>
                    <StatusBadge status={x.status} />
                    <Icon name={isOpen ? 'chevron-up' : 'chevron-down'} size={20} color={c.muted} />
                  </Pressable>
                </View>
                {x.flags.length || x.edited_since_import ? (
                  <View style={rs.chips}>
                    {x.flags.map((fl) => <Tag key={fl} label={FLAG_NAMES[fl] ?? fl.replace(/_/g, ' ')} tone="warn" />)}
                    {x.edited_since_import ? <Tag label="edited since import" /> : null}
                  </View>
                ) : null}
                {isOpen ? (
                  detailQ.isLoading ? <Loading /> : d ? (
                    <View style={{ gap: 6 }} testID={`v2-detail-${x.id}`}>
                      {metaLines(x.meta).map((l) => <AppText key={l} size={11} color={c.muted}>{l}</AppText>)}
                      <AppText size={11} color={c.muted}>Audio: not stored; generated on demand from the text when switched on.</AppText>
                      {preview?.context ? <AppText size={13}>{preview.context}</AppText> : null}
                      {(preview?.transcript ?? []).map((t: { speaker: string; text: string }, i: number) => (
                        <AppText key={i} size={12} color={c.onSurfaceTertiary}>{`${t.speaker}: ${t.text}`}</AppText>
                      ))}
                      {kind === 'listening' ? ((d.stored ?? d.draft)?.questions ?? []).map(
                        (qq: { prompt: string; options: string[]; answer: number; explanation?: string; evidence?: string }, i: number) => (
                          <AppText key={i} size={12} color={c.muted}>
                            {`${i + 1}. ${qq.prompt} → ${qq.options?.[qq.answer] ?? '?'}${qq.explanation ? ` (${qq.explanation})` : ''}${qq.evidence ? ` · evidence: “${qq.evidence}”` : ''}`}
                          </AppText>
                        )) : null}
                      {kind === 'drills' && preview ? (
                        <>
                          {preview.sound ? <AppText size={12}>{`IPA (author's guide, unverified): ${preview.sound.ipa}`}</AppText> : null}
                          {preview.pair ? <AppText size={12}>{`Pair: ${preview.pair.join(' / ')}`}</AppText> : null}
                          {preview.tip ? <AppText size={12} color={c.onSurfaceTertiary}>{preview.tip}</AppText> : null}
                          {(preview.examples ?? []).map((e: string) => <AppText key={e} size={12} color={c.muted}>{`• ${e}`}</AppText>)}
                        </>
                      ) : null}
                      {words && (d.stored ?? d.draft) ? (
                        <View style={{ gap: 4 }} testID={`v2-word-${x.id}`}>
                          {x.stored_differs ? (
                            <AppText size={12} color={c.error} testID={`v2-same-id-${x.id}`}>
                              A different, earlier word is stored under this id. The import did not overwrite it: the lines below
                              show the stored word, which is what learners would get if it were published.
                            </AppText>
                          ) : null}
                          {wordReviewLines(d.stored ?? d.draft ?? {}).map((l) => (
                            <AppText key={l} size={12} color={c.onSurfaceTertiary}>{l}</AppText>
                          ))}
                        </View>
                      ) : null}
                      {d.readiness.blocking.map((b) => <Tag key={b.code} label={`Blocks: ${qualityText(b.code)}`} tone="warn" />)}
                      {(d.readiness.warnings ?? []).map((w) => <Tag key={'w' + w.code} label={qualityText(w.code)} />)}
                      {(d.validation?.errors ?? []).map((v) => <Tag key={'ve' + v.code} label={`Invalid: ${qualityText(v.code)}`} tone="warn" />)}
                      {(d.validation?.warnings ?? []).map((v) => <Tag key={'vw' + v.code} label={qualityText(v.code)} />)}
                      {(d.audit ?? []).length ? <AppText size={12} weight="medium">Review history</AppText> : null}
                      {(d.audit ?? []).map((a) => <AppText key={a.id} size={11} color={c.muted}>{auditLine(a)}</AppText>)}
                      {d.stored && x.status === 'ARCHIVED' ? (
                        <>
                          <Input placeholder="Reason for reopening" value={reason[x.id] ?? ''}
                            onChangeText={(v) => setReason((r) => ({ ...r, [x.id]: v }))} testID={`v2-reopen-reason-${x.id}`} />
                          <Pressable onPress={() => run(x.id, () => (words ? adminApi.reopen(x.id, (reason[x.id] ?? '').trim())
                            : adminApi.contentV2Reopen(kind, x.id, (reason[x.id] ?? '').trim())), 'Reopened for review')}
                            disabled={busy || !reasonReady(reason[x.id])} style={[rs.action, rs.outline]} testID={`v2-reopen-${x.id}`}>
                            <AppText size={13} weight="medium" color={c.brand}>Reopen for review</AppText>
                          </Pressable>
                        </>
                      ) : null}
                      {!words && x.status !== 'NOT_IMPORTED' && x.status !== 'ARCHIVED' ? (
                        <>
                          {x.status === 'REVIEW' ? (
                            <>
                              <Pressable onPress={() => setReviewed((r) => ({ ...r, [x.id]: !r[x.id] }))} style={rs.check}
                                accessibilityRole="checkbox" accessibilityState={{ checked: !!reviewed[x.id] }} testID={`v2-reviewed-${x.id}`}>
                                <Icon name={reviewed[x.id] ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
                                <AppText size={13} style={{ flex: 1 }}>I reviewed this: accurate English, answers and explanations</AppText>
                              </Pressable>
                              {confirming === x.id ? (
                                <View style={{ gap: 6 }} testID={`v2-confirm-${x.id}`}>
                                  <AppText size={13} weight="medium">Publish to learners? Every learner will see it.</AppText>
                                  <Pressable onPress={() => { setConfirming(null); void run(x.id, () => adminApi.contentV2Publish(kind, x.id, !!reviewed[x.id]), 'Published'); }}
                                    disabled={busy} style={[rs.action, { backgroundColor: c.brand }]} testID={`v2-confirm-yes-${x.id}`}>
                                    <AppText size={13} weight="medium" color={c.onBrand}>Yes, publish</AppText>
                                  </Pressable>
                                  <Pressable onPress={() => setConfirming(null)} style={[rs.action, rs.outline]} testID={`v2-confirm-no-${x.id}`}>
                                    <AppText size={13} weight="medium" color={c.onSurfaceTertiary}>Cancel</AppText>
                                  </Pressable>
                                </View>
                              ) : (
                                <Pressable onPress={() => setConfirming(x.id)}
                                  disabled={busy || !reviewed[x.id]} style={[rs.action, { backgroundColor: c.brand, opacity: reviewed[x.id] ? 1 : 0.5 }]}
                                  testID={`v2-publish-${x.id}`}>
                                  <AppText size={13} weight="medium" color={c.onBrand}>Publish…</AppText>
                                </Pressable>
                              )}
                            </>
                          ) : null}
                          {x.status === 'REVIEW' || x.status === 'PUBLISHED' ? (
                            <>
                              <Input placeholder="Reason for rejecting" value={reason[x.id] ?? ''}
                                onChangeText={(v) => setReason((r) => ({ ...r, [x.id]: v }))} testID={`v2-reason-${x.id}`} />
                              <Pressable onPress={() => run(x.id, () => adminApi.contentV2Reject(kind, x.id, reason[x.id] ?? ''), 'Rejected (archived)')}
                                disabled={busy || (reason[x.id] ?? '').trim().length < 3} style={[rs.action, rs.outline]} testID={`v2-reject-${x.id}`}>
                                <AppText size={13} weight="medium" color={c.error}>Reject</AppText>
                              </Pressable>
                            </>
                          ) : null}
                        </>
                      ) : !words && x.status === 'NOT_IMPORTED' ? (
                        <AppText size={12} color={c.muted}>Not imported yet: it can be reviewed here after the owner runs the import.</AppText>
                      ) : null}
                    </View>
                  ) : <AppText size={12} color={c.muted}>Details could not load.</AppText>
                ) : null}
                {msg[x.id] ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg[x.id]}</AppText> : null}
              </Card>
            );
          })}
          <View style={rs.chips}>
            {offset > 0 ? <Chip label="Previous" onPress={() => { setOffset(Math.max(0, offset - PAGE)); setOpen(null); }} testID="v2-prev" /> : null}
            {data?.has_more ? <Chip label="Next" onPress={() => { setOffset(offset + PAGE); setOpen(null); }} testID="v2-next" /> : null}
          </View>
        </>
      )}
    </ScrollView>
  );
}

const rs = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  btn: { paddingHorizontal: 12, paddingVertical: 10, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', alignSelf: 'flex-start' },
  check: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  action: { alignItems: 'center', justifyContent: 'center', height: 44, borderRadius: 10 },
  outline: { backgroundColor: 'transparent', borderWidth: 1, borderColor: 'rgba(181,77,77,0.55)' },
});
