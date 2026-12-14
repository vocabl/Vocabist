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
import { facets, listeningMeta, type ListeningPage, type ListeningSummary } from '@/src/utils/contentV2';

/** Published listening exercises: search, type (genre) and level filters, load more. */
export default function ListeningScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const list = useLibraryList<ListeningSummary, 'items'>('/listening', 'items', 'genre');
  const { q, items, filters } = list;
  const first = list.first as ListeningPage | undefined;
  const filtered = filtersActive(filters);
  const empty = emptyCopy('listening', first, filters);
  return (
    <Screen testID="listening-screen" refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => q.refetch()}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="listening-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <ScreenHeader title="Listening" subtitle="Listen to a conversation or talk, answer the questions, then read the transcript." />
      <LibraryFilters search={list.search} onSearch={list.setSearch} placeholder="Search listening"
        categories={facets(first?.genres)} category={list.category} onCategory={list.setCategory}
        levels={levelChips(first?.levels)} level={list.level} onLevel={list.setLevel} testID="listening" />
      {q.isLoading ? <View style={{ gap: 10, marginTop: 16 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={84} />)}</View> :
        q.isError && !items.length ? (
          <EmptyState icon="wifi-off" title="Listening could not load" description="Check your connection and try again."
            action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'listening-retry' }} testID="listening-error" />
        ) : !items.length ? (
          <EmptyState icon="headphones" title={empty.title} description={empty.description} testID="listening-empty"
            action={filtered ? { label: 'Clear filters', onPress: list.clear, testID: 'listening-clear' } : undefined} />
        ) : (
          <>
            <AppText variant="caption" color={colors.muted} style={styles.count} testID="listening-count">
              {countLine(items.length, first?.total)}
            </AppText>
            <View style={{ gap: 10, marginTop: 8 }}>
              {items.map((x) => (
                <Pressable key={x.id} onPress={() => router.push(`/listening/${x.id}` as Href)} style={styles.card}
                  accessibilityRole="button" accessibilityLabel={`${x.title}, ${x.level}, ${x.genre_label ?? x.genre}${x.done ? ', done' : ''}`}
                  testID={`listening-${x.id}`}>
                  <View style={styles.head}>
                    <CefrBadge level={x.level} small />
                    <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{x.genre_label ?? x.genre}</AppText>
                    {x.done ? <Icon name="check-circle-outline" size={18} color={colors.success} /> : null}
                  </View>
                  <AppText variant="bodyStrong">{x.title}</AppText>
                  {x.context ? <AppText variant="caption" color={colors.onSurfaceTertiary} numberOfLines={2}>{x.context}</AppText> : null}
                  <AppText variant="caption" color={colors.muted}>{listeningMeta(x)}</AppText>
                </Pressable>
              ))}
            </View>
            {q.hasNextPage ? (
              <Button label="Load more" variant="secondary" size="md" loading={q.isFetchingNextPage}
                onPress={() => q.fetchNextPage()} style={styles.more} testID="listening-more" />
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
