import React from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { LibraryFilters } from '@/src/components/LibraryFilters';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useLibraryList } from '@/src/hooks/useLibraryList';
import { comparisonPair, type ComparisonSummary } from '@/src/utils/expressions';
import { countLine, emptyCopy, filtersActive, levelChips } from '@/src/utils/library';

export default function ComparisonsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const list = useLibraryList<ComparisonSummary, 'comparisons'>('/comparisons', 'comparisons');
  const { q, items, first, filters } = list;
  const empty = emptyCopy('comparisons', first, filters);
  const names = Object.fromEntries((first?.categories ?? []).map((c) => [c.slug, c.name]));
  return (
    <Screen testID="comparisons-screen" refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => q.refetch()}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="comparisons-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <ScreenHeader title="Easily confused words" subtitle="Borrow or lend? Say or tell? See the difference, then check yourself." />
      <LibraryFilters search={list.search} onSearch={list.setSearch} placeholder="Search words, e.g. affect"
        categories={first?.categories ?? []} category={list.category} onCategory={list.setCategory}
        levels={levelChips(first?.levels)} level={list.level} onLevel={list.setLevel} testID="comparisons" />
      {q.isLoading ? <View style={{ gap: 10, marginTop: 16 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={72} />)}</View> :
        q.isError && !items.length ? (
          <EmptyState icon="wifi-off" title="Comparisons could not load" description="Check your connection and try again."
            action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'comparisons-retry' }} testID="comparisons-error" />
        ) : !items.length ? (
          <EmptyState icon="call-split" title={empty.title} description={empty.description} testID="comparisons-empty"
            action={filtersActive(filters) ? { label: 'Clear filters', onPress: list.clear, testID: 'comparisons-clear' } : undefined} />
        ) : (
          <>
            <AppText variant="caption" color={colors.muted} style={styles.count} testID="comparisons-count">
              {countLine(items.length, first?.total)}
            </AppText>
            <View style={{ gap: 10, marginTop: 8 }}>
              {items.map((c) => (
                <Pressable key={c.id} onPress={() => router.push(`/comparisons/${c.id}` as Href)} style={styles.card}
                  accessibilityRole="button" accessibilityLabel={`${c.title}${c.done ? ', done' : ''}`} testID={`comparison-${c.id}`}>
                  <View style={styles.head}>
                    <CefrBadge level={c.level} small />
                    <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>
                      {comparisonPair(c)}{c.category && names[c.category] ? `  ·  ${names[c.category]}` : ''}
                    </AppText>
                    {c.done ? <Icon name="check-circle-outline" size={18} color={colors.success} /> : null}
                  </View>
                  <AppText variant="bodyStrong">{c.title}</AppText>
                  <AppText variant="caption" color={colors.onSurfaceTertiary}>{c.summary}</AppText>
                </Pressable>
              ))}
            </View>
            {q.hasNextPage ? (
              <Button label="Load more" variant="secondary" size="md" loading={q.isFetchingNextPage}
                onPress={() => q.fetchNextPage()} style={styles.more} testID="comparisons-more" />
            ) : null}
          </>
        )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  count: { marginTop: t.spacing.md },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 6 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  more: { marginTop: t.spacing.lg },
}));
