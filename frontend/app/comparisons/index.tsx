import React from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { api } from '@/src/api/client';
import { comparisonPair, type ComparisonSummary } from '@/src/utils/expressions';

export default function ComparisonsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const q = useQuery({ queryKey: ['comparisons'], queryFn: () => api<{ comparisons: ComparisonSummary[] }>('/comparisons') });
  return (
    <Screen testID="comparisons-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="comparisons-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <ScreenHeader title="Easily confused words" subtitle="Borrow or lend? Say or tell? See the difference, then check yourself." />
      {q.isLoading ? <View style={{ gap: 10 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={72} />)}</View> :
        !q.data?.comparisons.length ? (
          <EmptyState icon="call-split" title="Nothing here yet" description="Each comparison is checked by an editor first."
            testID="comparisons-empty" />
        ) : (
          <View style={{ gap: 10, marginTop: 16 }}>
            {q.data.comparisons.map((c) => (
              <Pressable key={c.id} onPress={() => router.push(`/comparisons/${c.id}` as Href)} style={styles.card}
                accessibilityRole="button" accessibilityLabel={`${c.title}${c.done ? ', done' : ''}`} testID={`comparison-${c.id}`}>
                <View style={styles.head}>
                  <CefrBadge level={c.level} small />
                  <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{comparisonPair(c)}</AppText>
                  {c.done ? <Icon name="check-circle-outline" size={18} color={colors.success} /> : null}
                </View>
                <AppText variant="bodyStrong">{c.title}</AppText>
                <AppText variant="caption" color={colors.onSurfaceTertiary}>{c.summary}</AppText>
              </Pressable>
            ))}
          </View>
        )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 6 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
}));
