import React, { useState } from 'react';
import { View, Pressable, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Icon } from '@/src/components/Icon';
import { Input } from '@/src/components/Input';
import { ApiError } from '@/src/api/client';
import { adminApi } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, StatusBadge, adminStyles } from '@/src/components/admin/AdminUI';
import { gateCodes, qualityText } from '@/src/utils/adminReview';
import { ScrollView } from '@/src/components/Scrollable';

/**
 * Confused-word comparisons: read the full comparison (answers, explanations, audit), then
 * publish or archive with a reason. The server gate runs on every publish; AI-written
 * comparisons also need "I reviewed this". Curated ones are imported as REVIEW only.
 */
export default function AdminComparisons() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-comparisons'], queryFn: () => adminApi.comparisons() });
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState<Record<string, string>>({});
  const detailQ = useQuery({ queryKey: ['admin-comparison', open], enabled: !!open, queryFn: () => adminApi.comparison(open as string) });

  const run = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); setMsg((m) => ({ ...m, [key]: ok })); await q.refetch(); if (open) detailQ.refetch(); }
    catch (e) {
      const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
      const text = e instanceof Error && e.message ? e.message : 'Failed';
      setMsg((m) => ({ ...m, [key]: codes.length ? `${text}: ${codes.map(qualityText).join('; ')}` : text }));
    } finally { setBusy(false); }
  };

  const items = q.data?.comparisons ?? [];
  const d = detailQ.data?.comparison;

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Confused words" subtitle={`${items.filter((x) => x.status === 'REVIEW').length} awaiting review`} />
      <Pressable onPress={() => run('import', () => adminApi.importComparisons(), 'Imported curated comparisons as REVIEW')}
        disabled={busy} style={rs.btn} testID="comparisons-import">
        <AppText size={13} color={c.brand}>Import curated comparisons (as REVIEW)</AppText>
      </Pressable>
      {msg.import ? <AppText size={11} color={c.muted}>{msg.import}</AppText> : null}
      {q.isLoading ? <Loading /> : q.isError ? (
        <AppText size={13} color={c.muted}>Comparisons need migration 023 on this server.</AppText>
      ) : items.map((x) => (
        <Card key={x.id} padded style={{ gap: 8 }} testID={`admin-comparison-${x.id}`}>
          <Pressable onPress={() => setOpen(open === x.id ? null : x.id)} style={rs.head}>
            <View style={{ flex: 1 }}>
              <AppText weight="semibold" size={15}>{x.title}</AppText>
              <AppText size={12} color={c.muted}>{x.level} · {x.provenance}{x.reviewed_by ? ` · reviewed by ${x.reviewed_by}` : ''}</AppText>
            </View>
            <StatusBadge status={x.status} />
            <Icon name={open === x.id ? 'chevron-up' : 'chevron-down'} size={20} color={c.muted} />
          </Pressable>
          {x.quality.blocking.length || x.quality.warnings.length ? (
            <View style={rs.tags}>
              {x.quality.blocking.map((k) => <Tag key={'b' + k} label={`Blocks: ${qualityText(k)}`} tone="warn" />)}
              {x.quality.warnings.map((k) => <Tag key={'w' + k} label={qualityText(k)} />)}
            </View>
          ) : null}
          {open === x.id && d ? (
            <View style={{ gap: 6 }}>
              <AppText size={13}>{d.summary}</AppText>
              {(d.items || []).map((it: { headword: string; meaning: string; grammar: string; example: string }) => (
                <AppText key={it.headword} size={12} color={c.onSurfaceTertiary}>{`${it.headword}: ${it.meaning} (${it.grammar}) — “${it.example}”`}</AppText>
              ))}
              {(d.questions || []).map((qq: { prompt: string; options: string[]; answer: number; explanation: string }, i: number) => (
                <AppText key={i} size={12} color={c.muted}>{`${i + 1}. ${qq.prompt} → ${qq.options[qq.answer]} (${qq.explanation})`}</AppText>
              ))}
              {(detailQ.data?.audit || []).slice(0, 5).map((a: { id: number; action: string; actor: string; to_status?: string; created_at?: string }) => (
                <AppText key={a.id} size={11} color={c.muted}>{`${a.created_at ?? ''} ${a.action} ${a.to_status ?? ''} by ${a.actor}`}</AppText>
              ))}
              {x.provenance === 'AI_GENERATED' ? (
                <Pressable onPress={() => setReviewed((r) => ({ ...r, [x.id]: !r[x.id] }))} style={rs.check}
                  accessibilityRole="checkbox" accessibilityState={{ checked: !!reviewed[x.id] }}>
                  <Icon name={reviewed[x.id] ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
                  <AppText size={13} style={{ flex: 1 }}>I reviewed this comparison: accurate meanings, grammar and answers</AppText>
                </Pressable>
              ) : null}
              <View style={rs.actions}>
                {x.status !== 'PUBLISHED' ? (
                  <Pressable onPress={() => run(x.id, () => adminApi.publishComparison(x.id, !!reviewed[x.id]), 'Published')}
                    disabled={busy} style={[rs.action, { backgroundColor: c.brand }]} testID={`comparison-publish-${x.id}`}>
                    <AppText size={13} weight="medium" color={c.onBrand}>Publish</AppText>
                  </Pressable>
                ) : null}
              </View>
              {x.status !== 'ARCHIVED' ? (
                <View style={{ gap: 6 }}>
                  <Input placeholder="Reason for rejecting or archiving" value={reason[x.id] ?? ''}
                    onChangeText={(v) => setReason((r) => ({ ...r, [x.id]: v }))} />
                  <Pressable onPress={() => run(x.id, () => adminApi.archiveComparison(x.id, reason[x.id] ?? ''), 'Archived')}
                    disabled={busy || !(reason[x.id] ?? '').trim()} style={[rs.action, rs.outline]} testID={`comparison-archive-${x.id}`}>
                    <AppText size={13} weight="medium" color={c.error}>Reject / archive</AppText>
                  </Pressable>
                </View>
              ) : null}
            </View>
          ) : null}
          {msg[x.id] ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg[x.id]}</AppText> : null}
        </Card>
      ))}
    </ScrollView>
  );
}

const rs = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tags: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  btn: { paddingHorizontal: 12, paddingVertical: 10, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', alignSelf: 'flex-start' },
  check: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  actions: { flexDirection: 'row', gap: 8, marginTop: 4 },
  action: { flex: 1, alignItems: 'center', justifyContent: 'center', height: 44, borderRadius: 10 },
  outline: { backgroundColor: 'transparent', borderWidth: 1, borderColor: 'rgba(181,77,77,0.55)' },
});
