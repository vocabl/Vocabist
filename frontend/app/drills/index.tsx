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
import { countLine, emptyCopy, filtersActive, levelChips } from '@/src/utils/library';
import { facets, type Drill, type DrillPage } from '@/src/utils/contentV2';

/** Published Listen and Repeat drills: search, focus (sound, stress, linking...) and level filters. */
export default function DrillsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const list = useLibraryList<Drill, 'items'>('/drills', 'items', 'focus');
  const { q, items, filters } = list;
  const first = list.first as DrillPage | undefined;
  const filtered = filtersActive(filters);
  const empty = emptyCopy('drills', first, filters);
  return (
    <Screen testID="drills-screen" refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => q.refetch()}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="drills-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <ScreenHeader title="Listen and Repeat" subtitle="Short pronunciation drills: sounds, stress, linking and everyday sentences." />
      <LibraryFilters search={list.search} onSearch={list.setSearch} placeholder="Search drills"
        categories={facets(first?.focus)} category={list.category} onCategory={list.setCategory}
        levels={levelChips(first?.levels)} level={list.level} onLevel={list.setLevel} testID="drills" />
      {q.isLoading ? <View style={{ gap: 10, marginTop: 16 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={72} />)}</View> :
        q.isError && !items.length ? (
          <EmptyState icon="wifi-off" title="Drills could not load" description="Check your connection and try again."
            action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'drills-retry' }} testID="drills-error" />
        ) : !items.length ? (
          <EmptyState icon="account-voice" title={empty.title} description={empty.description} testID="drills-empty"
            action={filtered ? { label: 'Clear filters', onPress: list.clear, testID: 'drills-clear' } : undefined} />
        ) : (
          <>
            <AppText variant="caption" color={colors.muted} style={styles.count} testID="drills-count">
              {countLine(items.length, first?.total)}
            </AppText>
            <View style={{ gap: 10, marginTop: 8 }}>
              {items.map((d) => (
                <Pressable key={d.id} onPress={() => router.push(`/drills/${d.id}` as Href)} style={styles.card}
                  accessibilityRole="button" accessibilityLabel={`${d.text}, ${d.level}, ${d.focus_label ?? d.focus}${d.done ? ', practised' : ''}`}
                  testID={`drill-${d.id}`}>
                  <View style={styles.head}>
                    <CefrBadge level={d.level} small />
                    <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{d.focus_label ?? d.focus}</AppText>
                    {d.done ? <Icon name="check-circle-outline" size={18} color={colors.success} /> : null}
                  </View>
                  <AppText variant="bodyStrong" numberOfLines={2}>{d.pair?.length ? d.pair.join(' · ') : d.text}</AppText>
                  {d.tip ? <AppText variant="caption" color={colors.onSurfaceTertiary} numberOfLines={2}>{d.tip}</AppText> : null}
                </Pressable>
              ))}
            </View>
            {q.hasNextPage ? (
              <Button label="Load more" variant="secondary" size="md" loading={q.isFetchingNextPage}
                onPress={() => q.fetchNextPage()} style={styles.more} testID="drills-more" />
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
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  more: { marginTop: t.spacing.lg },
}));
