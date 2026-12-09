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
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useLibraryList } from '@/src/hooks/useLibraryList';
import { countLine, emptyCopy, filtersActive, levelChips } from '@/src/utils/library';
import { groupScenarios, type ScenarioSummary } from '@/src/utils/paths';

export default function ScenariosScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const list = useLibraryList<ScenarioSummary, 'scenarios'>('/scenarios', 'scenarios');
  const { q, items, first, filters } = list;
  const filtered = filtersActive(filters);
  const empty = emptyCopy('scenarios', first, filters);
  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="scenarios-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  // with a filter the list is one flat result list; without, goals first
  const groups = filtered ? [{ title: 'Results', items }] : groupScenarios(items);
  return (
    <Screen testID="scenarios-screen" refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => q.refetch()}>
      {back}
      <ScreenHeader title="Real-world English" subtitle="Short situations where you choose what to say and why." />
      <LibraryFilters search={list.search} onSearch={list.setSearch} placeholder="Search situations"
        categories={first?.categories ?? []} category={list.category} onCategory={list.setCategory}
        levels={levelChips(first?.levels)} level={list.level} onLevel={list.setLevel} testID="scenarios" />
      {q.isLoading ? <View style={{ gap: 10, marginTop: 16 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={84} />)}</View> :
        q.isError && !items.length ? (
          <EmptyState icon="wifi-off" title="Situations could not load" description="Check your connection and try again."
            action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'scenarios-retry' }} testID="scenarios-error" />
        ) : !items.length ? (
          <EmptyState icon="forum-outline" title={empty.title} description={empty.description} testID="scenarios-empty"
            action={filtered ? { label: 'Clear filters', onPress: list.clear, testID: 'scenarios-clear' } : undefined} />
        ) : (
          <>
            <AppText variant="caption" color={colors.muted} style={styles.count} testID="scenarios-count">
              {countLine(items.length, first?.total)}
            </AppText>
            {groups.map((g) => (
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
            {q.hasNextPage ? (
              <Button label="Load more" variant="secondary" size="md" loading={q.isFetchingNextPage}
                onPress={() => q.fetchNextPage()} style={styles.more} testID="scenarios-more" />
            ) : null}
          </>
        )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  count: { marginTop: t.spacing.md },
  section: { marginTop: t.spacing.lg, gap: 8 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 6 },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  more: { marginTop: t.spacing.lg },
}));
