import React, { useState } from 'react';
import { View, Pressable, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Icon } from '@/src/components/Icon';
import { ApiError } from '@/src/api/client';
import { adminApi, type AdminScenario } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, StatusBadge, adminStyles } from '@/src/components/admin/AdminUI';
import { gateCodes, qualityText } from '@/src/utils/adminReview';
import { ScrollView } from '@/src/components/Scrollable';

/**
 * Scenario review: read the full situation (with answers and explanations), then publish.
 * Publishing runs the server gate every time; AI-written scenarios need "I reviewed this".
 * Curated scenarios from the repository are imported as REVIEW and never published automatically.
 */
export default function AdminScenarios() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-scenarios'], queryFn: () => adminApi.scenarios() });
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const detailQ = useQuery({ queryKey: ['admin-scenario', open], enabled: !!open,
    queryFn: () => adminApi.scenario(open as string) });

  const run = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); setMsg((m) => ({ ...m, [key]: ok })); await q.refetch(); if (open) detailQ.refetch(); }
    catch (e) {
      const codes = e instanceof ApiError ? gateCodes(e.detail) : [];
      const text = e instanceof Error && e.message ? e.message : 'Failed';
      setMsg((m) => ({ ...m, [key]: codes.length ? `${text}: ${codes.map(qualityText).join('; ')}` : text }));
    } finally { setBusy(false); }
  };

  const items: AdminScenario[] = q.data?.scenarios ?? [];
  const sd = detailQ.data?.scenario;

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Scenarios" subtitle={`${items.filter((s) => s.status === 'REVIEW').length} awaiting review`} />
      <Pressable onPress={() => run('import', () => adminApi.importScenarios(), 'Imported curated scenarios as REVIEW')}
        disabled={busy} style={rs.btn} testID="scenarios-import">
        <AppText size={13} color={c.brand}>Import curated scenarios (as REVIEW)</AppText>
      </Pressable>
      {msg.import ? <AppText size={11} color={c.muted}>{msg.import}</AppText> : null}

      {q.isLoading ? <Loading /> : q.isError ? (
        <AppText size={13} color={c.muted}>Scenarios need migration 022 on this server.</AppText>
      ) : items.map((s) => (
        <Card key={s.id} padded style={{ gap: 8 }} testID={`admin-scenario-${s.id}`}>
          <Pressable onPress={() => setOpen(open === s.id ? null : s.id)} style={rs.head}>
            <View style={{ flex: 1 }}>
              <AppText weight="semibold" size={15}>{s.title}</AppText>
              <AppText size={12} color={c.muted}>{s.level} · {s.category_label} · {s.questions} questions · {s.provenance}</AppText>
            </View>
            <StatusBadge status={s.status} />
            <Icon name={open === s.id ? 'chevron-up' : 'chevron-down'} size={20} color={c.muted} />
          </Pressable>
          {s.quality.blocking.length || s.quality.warnings.length ? (
            <View style={rs.tags}>
              {s.quality.blocking.map((x) => <Tag key={'b' + x} label={`Blocks: ${qualityText(x)}`} tone="warn" />)}
              {s.quality.warnings.map((x) => <Tag key={'w' + x} label={qualityText(x)} />)}
            </View>
          ) : null}
          {open === s.id && sd ? (
            <View style={{ gap: 6 }}>
              <AppText size={13}>{sd.context}</AppText>
              {(sd.dialogue || []).map((d: { speaker: string; text: string }, i: number) => (
                <AppText key={i} size={12} color={c.onSurfaceTertiary}>{`${d.speaker}: ${d.text}`}</AppText>
              ))}
              {(sd.questions || []).map((qq: { prompt: string; options: string[]; answer: number; explanation: string }, i: number) => (
                <View key={i} style={{ gap: 2, marginTop: 4 }}>
                  <AppText size={12} weight="medium">{`${i + 1}. ${qq.prompt}`}</AppText>
                  {qq.options.map((o, oi) => (
                    <AppText key={oi} size={12} color={oi === qq.answer ? c.success : c.muted}>{`${oi === qq.answer ? '✓' : '·'} ${o}`}</AppText>
                  ))}
                  <AppText size={11} color={c.muted}>{qq.explanation}</AppText>
                </View>
              ))}
              {s.provenance === 'AI_GENERATED' ? (
                <Pressable onPress={() => setReviewed((r) => ({ ...r, [s.id]: !r[s.id] }))} style={rs.check}
                  accessibilityRole="checkbox" accessibilityState={{ checked: !!reviewed[s.id] }} testID={`scenario-reviewed-${s.id}`}>
                  <Icon name={reviewed[s.id] ? 'checkbox-marked' : 'checkbox-blank-outline'} size={20} color={c.brand} />
                  <AppText size={13} style={{ flex: 1 }}>I reviewed this scenario: natural English, correct answers, no stereotypes</AppText>
                </Pressable>
              ) : null}
              <View style={rs.actions}>
                {s.status !== 'PUBLISHED' ? (
                  <Pressable onPress={() => run(s.id, () => adminApi.publishScenario(s.id, !!reviewed[s.id]), 'Published')}
                    disabled={busy} style={[rs.action, { backgroundColor: c.brand }]} testID={`scenario-publish-${s.id}`}>
                    <AppText size={13} weight="medium" color={c.onBrand}>Publish</AppText>
                  </Pressable>
                ) : null}
                {s.status !== 'ARCHIVED' ? (
                  <Pressable onPress={() => run(s.id, () => adminApi.archiveScenario(s.id), 'Archived')} disabled={busy}
                    style={[rs.action, rs.outline]} testID={`scenario-archive-${s.id}`}>
                    <AppText size={13} weight="medium" color={c.error}>Archive</AppText>
                  </Pressable>
                ) : null}
              </View>
            </View>
          ) : null}
          {msg[s.id] ? <AppText size={11} color={c.muted} accessibilityLiveRegion="polite">{msg[s.id]}</AppText> : null}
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
