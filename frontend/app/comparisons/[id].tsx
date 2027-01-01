import React, { useState } from 'react';
import { View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { answersReady, type CheckResult } from '@/src/utils/learning';
import { VARIANT_LABEL } from '@/src/utils/paths';

type Comparison = {
  id: string; title: string; level: string; summary: string;
  items: {
    headword: string; meaning: string; grammar: string; example: string; word_id: string | null;
    part_of_speech?: string; use?: string; examples?: string[]; confusion?: string;
  }[];
  typical_errors: { wrong: string; right: string }[];
  questions: { prompt: string; options: string[] }[];
  regional_notes: { variant: string; note: string }[];
};

function comparisonSummary(r: CheckResult): string {
  if (r.total === 0) return 'Done.';
  if (r.correct === r.total) return `All ${r.total} right. Nice contrast check.`;
  if (r.correct >= r.total - 1) return `${r.correct} of ${r.total} right. Review the note above for the one you missed.`;
  return `${r.correct} of ${r.total} right. Compare the examples and try again.`;
}

export default function ComparisonScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <ComparisonContent key={String(id ?? '')} id={String(id ?? '')} />;
}

function ComparisonContent({ id }: { id: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['comparison', id], queryFn: () => api<{ comparison: Comparison }>(`/comparisons/${id}`), enabled: Boolean(id) });
  const [picked, setPicked] = useState<Record<number, number>>({});
  const [result, setResult] = useState<CheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const c = q.data?.comparison;
  const ready = answersReady(c?.questions ?? [], picked);

  const check = async () => {
    if (!ready || checking) return;
    setChecking(true);
    try {
      setResult(await api<CheckResult>(`/comparisons/${id}/check`, { method: 'POST', body: { answers: ready } }));
      qc.invalidateQueries({ queryKey: ['comparisons'] });
    } catch { toast.show('Could not check your answers. Please try again.', 'error'); }
    finally { setChecking(false); }
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/comparisons' as Href))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="comparison-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  if (q.isLoading) return <Screen testID="comparison-screen">{back}<Skeleton height={200} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="comparison-screen">{back}
        <EmptyState icon="cloud-off-outline" title="Could not load this comparison"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="comparison-error" />
      </Screen>
    );
  }
  if (!c) {
    return <Screen testID="comparison-screen">{back}<EmptyState icon="alert-circle-outline" title="This comparison isn't available" /></Screen>;
  }

  return (
    <Screen testID="comparison-screen">
      {back}
      <CefrBadge level={c.level} small />
      <AppText variant="display" accessibilityRole="header" style={{ marginTop: 6 }}>{c.title}</AppText>
      <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 6, lineHeight: 22 }}>{c.summary}</AppText>

      <View style={styles.section}>
        {c.items.map((it) => (
          <View key={it.headword} style={styles.card} testID={`comparison-item-${it.headword}`}>
            <Pressable disabled={!it.word_id} onPress={() => it.word_id && router.push(`/word/${it.word_id}` as Href)}
              accessibilityRole={it.word_id ? 'link' : undefined}>
              <AppText variant="title" color={it.word_id ? colors.brand : colors.onSurface}>{it.headword}</AppText>
            </Pressable>
            {it.part_of_speech ? <AppText variant="caption" color={colors.muted}>{it.part_of_speech}</AppText> : null}
            <AppText variant="body">{it.meaning}</AppText>
            {it.use ? <AppText variant="body" color={colors.onSurfaceTertiary}>{`When to use it: ${it.use}`}</AppText> : null}
            <AppText variant="caption" color={colors.muted}>{it.grammar}</AppText>
            {(it.examples?.length ? it.examples : [it.example]).map((ex) => (
              <AppText key={ex} variant="body" color={colors.onSurfaceTertiary} style={{ fontStyle: 'italic' }}>{`“${ex}”`}</AppText>
            ))}
          </View>
        ))}
      </View>

      {c.typical_errors.length ? (
        <View style={styles.section} testID="comparison-errors">
          <SectionHeader title="Typical mistakes" />
          {c.typical_errors.map((e) => (
            <View key={e.wrong} style={{ gap: 2, marginBottom: 6 }}>
              <AppText variant="body" color={colors.onWarningSoft}>{`✗ ${e.wrong}`}</AppText>
              <AppText variant="body" color={colors.success}>{`✓ ${e.right}`}</AppText>
            </View>
          ))}
        </View>
      ) : null}

      {c.regional_notes.length ? (
        <View style={styles.section}>
          <SectionHeader title="Regional English" />
          {c.regional_notes.map((r) => (
            <AppText key={r.variant + r.note} variant="body">
              <AppText variant="bodyStrong">{`${VARIANT_LABEL[r.variant] ?? r.variant}: `}</AppText>{r.note}
            </AppText>
          ))}
        </View>
      ) : null}

      <View style={styles.section} testID="comparison-questions">
        <SectionHeader title="Check yourself" />
        {c.questions.map((qq, qi) => {
          const r = result?.results[qi];
          return (
            <View key={qi} style={{ gap: 6, marginTop: 8 }}>
              <AppText variant="bodyStrong">{qq.prompt}</AppText>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {qq.options.map((o, oi) => {
                  const sel = picked[qi] === oi;
                  const right = r && r.answer === oi;
                  const wrong = r && sel && !r.correct;
                  return (
                    <Pressable key={oi} disabled={!!result} onPress={() => setPicked((p) => ({ ...p, [qi]: oi }))}
                      accessibilityRole="radio" accessibilityState={{ selected: sel }} testID={`comparison-q-${qi}-${oi}`}
                      style={[styles.option, sel && { borderColor: colors.brand },
                        right && { borderColor: colors.success, backgroundColor: colors.successSoft },
                        wrong && { borderColor: colors.warning, backgroundColor: colors.warningSoft }]}>
                      <AppText variant="label">{o}</AppText>
                    </Pressable>
                  );
                })}
              </View>
              {r?.explanation ? <AppText variant="caption" color={colors.muted}>{r.explanation}</AppText> : null}
            </View>
          );
        })}
        {result ? (
          <View style={{ gap: 8, marginTop: 12 }} accessibilityLiveRegion="polite">
            <AppText variant="bodyStrong" testID="comparison-score">{comparisonSummary(result)}</AppText>
            <Button label="Try again" variant="secondary" size="md" onPress={() => { setResult(null); setPicked({}); }} />
          </View>
        ) : (
          <Button label="Check answers" size="md" style={{ marginTop: 12 }} disabled={!ready} loading={checking} onPress={check}
            testID="comparison-check" />
        )}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  section: { marginTop: t.spacing.xl, gap: 10 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 4 },
  option: { paddingHorizontal: 16, minHeight: 44, justifyContent: 'center', borderRadius: t.radius.sm, borderWidth: 1,
    borderColor: t.colors.border },
}));
