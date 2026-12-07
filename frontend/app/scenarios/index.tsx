import React from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { api } from '@/src/api/client';
import { groupScenarios, type ScenarioSummary } from '@/src/utils/paths';

type Resp = { available: boolean; scenarios: ScenarioSummary[] };

export default function ScenariosScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const q = useQuery({ queryKey: ['scenarios'], queryFn: () => api<Resp>('/scenarios') });
  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="scenarios-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  return (
    <Screen testID="scenarios-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {back}
      <ScreenHeader title="Real-world English" subtitle="Short situations where you choose what to say and why." />
      {q.isLoading ? <View style={{ gap: 10 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={84} />)}</View> :
        !q.data?.scenarios.length ? (
          <EmptyState icon="forum-outline" title="No situations yet"
            description="Each situation is checked by an editor before it appears here." testID="scenarios-empty" />
        ) : groupScenarios(q.data.scenarios).map((g) => (
          <View key={g.title} style={styles.section}>
            <SectionHeader title={g.title} />
            <View style={{ gap: 10 }}>
              {g.items.map((s) => (
                <Pressable key={s.id} onPress={() => router.push(`/scenarios/${s.id}` as Href)} style={styles.card}
                  accessibilityRole="button" accessibilityLabel={`${s.title}, ${s.level}, ${s.category_label}${s.done ? ', done' : ''}`}
                  testID={`scenario-${s.id}`}>
                  <View style={styles.head}>
                    <CefrBadge level={s.level} small />
                    <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{s.category_label}</AppText>
                    {s.done ? <Icon name="check-circle-outline" size={18} color={colors.success} /> : null}
                  </View>
                  <AppText variant="bodyStrong">{s.title}</AppText>
                  <AppText variant="caption" color={colors.onSurfaceTertiary}>{s.objective}</AppText>
                </Pressable>
              ))}
            </View>
          </View>
        ))}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  section: { marginTop: t.spacing.xl, gap: 8 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 6 },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
}));
