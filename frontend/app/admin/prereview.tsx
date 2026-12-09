import React, { useState } from 'react';
import { View, Pressable, RefreshControl, StyleSheet } from 'react-native';
import { useLocalSearchParams } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { ApiError } from '@/src/api/client';
import { adminApi } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import {
  KINDS, attentionChecks, countsLine, outcomeText, outcomeTone, runSummary, splitSubject, type PrereviewKind,
} from '@/src/utils/prereview';
import { ScrollView } from '@/src/components/Scrollable';

/**
 * NVIDIA editorial pre-review. Advice for the editor: it never approves, edits or publishes
 * content. Each result shows the original next to any suggestion; accepting a suggestion is an
 * audited edit and the item stays in review until a person publishes it.
 */
export default function AdminPrereview() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ kind?: string; id?: string }>();
  const [kind, setKind] = useState<PrereviewKind>((KINDS as string[]).includes(String(params.kind)) ? (params.kind as PrereviewKind) : 'word');
  const [open, setOpen] = useState<string | null>(params.id ? `${params.kind || 'word'}:${params.id}` : null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const statusQ = useQuery({ queryKey: ['prereview-status'], queryFn: adminApi.prereviewStatus });
  const listQ = useQuery({ queryKey: ['prereview-list', kind], queryFn: () => adminApi.prereviewList(kind) });
  const sel = open ? splitSubject(open) : null;
  const detailQ = useQuery({ queryKey: ['prereview-detail', open], enabled: !!sel,
    queryFn: () => adminApi.prereviewDetail(sel!.kind, sel!.id) });

  const errText = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

  const run = async (ids?: string[]) => {
    setBusy('run');
    setMsg(null);
    try {
      const r = await adminApi.prereviewRun(kind, ids ? { ids } : { limit: 5 });
      setMsg(runSummary(r));
      await Promise.all([listQ.refetch(), detailQ.refetch()]);
    } catch (e) {
      setMsg(e instanceof ApiError && e.status === 503 ? errText(e, 'Pre-review is unavailable') : errText(e, 'Pre-review failed'));
    } finally { setBusy(null); }
  };

  const accept = async (field: string) => {
    if (!detailQ.data || !sel) return;
    setBusy('accept:' + field);
    try {
      await adminApi.prereviewAccept(sel.id, [field], detailQ.data.content_hash);
      setMsg(`Applied the suggested ${field} as an edit. The word is still in review.`);
      await Promise.all([detailQ.refetch(), listQ.refetch()]);
    } catch (e) { setMsg(errText(e, 'Could not apply the suggestion')); }
    finally { setBusy(null); }
  };

  const st = statusQ.data;
  const d = detailQ.data;
  const review = d?.review;

  return (
    <ScrollView style={styles.scroll}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}
      refreshControl={<RefreshControl refreshing={listQ.isFetching && !listQ.isLoading} onRefresh={listQ.refetch} tintColor={c.brand} />}>
      <AdminHeader title="NVIDIA pre-review" subtitle={countsLine(listQ.data?.counts)} />
      <AppText size={12} color={c.muted}>
        AI advice for your review. It never approves or publishes anything: every item still needs your
        “I reviewed this” before learners see it.
      </AppText>
      {st && !st.nvidia_configured ? (
        <AppText size={12} color={c.onSurfaceTertiary} testID="prereview-no-nvidia">
          NVIDIA is not configured on the server, so new pre-reviews cannot run. Import and human review still work.
        </AppText>
      ) : null}
      {st && !st.storage_available ? (
        <AppText size={12} color={c.error}>Pre-review storage needs migration 024 on the database.</AppText>
      ) : null}

      <View style={pStyles.row}>
        {KINDS.map((k) => (
          <Pressable key={k} onPress={() => { setKind(k); setOpen(null); }} testID={`prereview-kind-${k}`}
            accessibilityRole="button" accessibilityState={{ selected: kind === k }}
            style={[pStyles.chip, kind === k && { borderColor: c.brand, backgroundColor: c.brand + '14' }]}>
            <AppText size={12} color={kind === k ? c.brand : c.onSurfaceTertiary}>{k}</AppText>
          </Pressable>
        ))}
      </View>
      <Pressable onPress={() => run()} disabled={!!busy || !st?.nvidia_configured} style={[pStyles.btn, !st?.nvidia_configured && { opacity: 0.4 }]}
        accessibilityRole="button" testID="prereview-run">
        <AppText size={13} color={c.brand}>{busy === 'run' ? 'Pre-reviewing… (up to a few minutes)' : `Pre-review the next 5 ${kind}s in review`}</AppText>
      </Pressable>
      {msg ? <AppText size={12} color={c.muted} accessibilityLiveRegion="polite" testID="prereview-msg">{msg}</AppText> : null}

      {listQ.isLoading ? <Loading /> : listQ.isError ? (
        <AppText size={12} color={c.error}>{errText(listQ.error, 'Could not load pre-reviews')}</AppText>
      ) : (listQ.data?.items ?? []).length === 0 ? (
        <AppText size={13} color={c.muted} testID="prereview-empty">No pre-reviews for this content type yet.</AppText>
      ) : (listQ.data?.items ?? []).map((it) => (
        <Card key={it.subject} padded style={{ gap: 6 }} testID={`prereview-${it.subject}`}>
          <Pressable onPress={() => setOpen(open === it.subject ? null : it.subject)} style={{ gap: 4 }}>
            <AppText weight="semibold" size={15}>{splitSubject(it.subject).id}</AppText>
            <View style={pStyles.row}>
              <Tag label={outcomeText(it.outcome)} tone={outcomeTone(it.outcome)} />
              {it.suggestions ? <Tag label={`${it.suggestions} suggestion${it.suggestions === 1 ? '' : 's'}`} /> : null}
              {it.human_verification_important ? <Tag label="Check closely" tone="warn" /> : null}
            </View>
          </Pressable>
          {open === it.subject ? (
            detailQ.isLoading || !d ? <Loading /> : (
              <View style={{ gap: 8 }}>
                <AppText size={11} color={c.muted}>{`Status ${d.status ?? '—'} · ${d.provenance ?? '—'}${review ? ` · ${review.model}` : ''}`}</AppText>
                {!review ? (
                  <View style={{ gap: 6 }}>
                    <AppText size={12} color={c.onSurfaceTertiary}>The content changed after this pre-review, so it is out of date.</AppText>
                    <Pressable onPress={() => run([d.id])} disabled={!!busy || !st?.nvidia_configured} style={pStyles.btn}>
                      <AppText size={12} color={c.brand}>Pre-review this item again</AppText>
                    </Pressable>
                  </View>
                ) : (
                  <>
                    {attentionChecks(review.checks).map((ch) => (
                      <AppText key={ch.code} size={12} color={ch.status === 'fail' ? c.error : c.onSurfaceTertiary}>
                        {`${ch.status === 'fail' ? 'Problem' : 'Unsure'} · ${ch.label}${ch.note ? `: ${ch.note}` : ''}`}
                      </AppText>
                    ))}
                    {review.issues.map((i, n) => (
                      <AppText key={'i' + n} size={12} color={c.onSurfaceTertiary}>{`${i.severity} · ${i.field || 'content'}: ${i.problem}`}</AppText>
                    ))}
                    {review.uncertainties.map((u, n) => (
                      <AppText key={'u' + n} size={12} color={c.onSurfaceTertiary}>{`Verify: ${u}`}</AppText>
                    ))}
                    {review.suggestions.map((s) => (
                      <View key={s.field} style={pStyles.compare} testID={`suggestion-${s.field}`}>
                        <AppText size={11} weight="medium" color={c.muted}>{s.field}</AppText>
                        <AppText size={12} color={c.onSurfaceTertiary}>{`Now: ${s.original ?? '(see the content)'}`}</AppText>
                        <AppText size={12}>{`Suggested: ${s.suggested}`}</AppText>
                        {s.reason ? <AppText size={11} color={c.muted}>{s.reason}</AppText> : null}
                        {s.acceptable && d.kind === 'word' && d.status === 'REVIEW' ? (
                          <Pressable onPress={() => accept(s.field)} disabled={!!busy} style={pStyles.btn}
                            accessibilityRole="button" testID={`accept-${s.field}`}>
                            <AppText size={12} color={c.brand}>{busy === 'accept:' + s.field ? 'Applying…' : 'Use this (as an edit)'}</AppText>
                          </Pressable>
                        ) : (
                          <AppText size={11} color={c.muted}>Edit this by hand if you agree.</AppText>
                        )}
                      </View>
                    ))}
                    {!review.suggestions.length && !review.issues.length ? (
                      <AppText size={12} color={c.muted}>No suggestions. Still check it yourself before publishing.</AppText>
                    ) : null}
                  </>
                )}
              </View>
            )
          ) : null}
        </Card>
      ))}
    </ScrollView>
  );
}

const pStyles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 14, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', minHeight: 32, justifyContent: 'center' },
  btn: { paddingHorizontal: 10, paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', backgroundColor: 'rgba(135,146,165,0.16)', alignSelf: 'flex-start' },
  compare: { gap: 2, padding: 8, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.3)' },
});
