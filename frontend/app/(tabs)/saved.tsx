import React from 'react';
import { View, RefreshControl } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Skeleton } from '@/src/components/Skeleton';
import { WordRow, WordRowItem } from '@/src/components/WordRow';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { FlatList } from '@/src/components/Scrollable';

type SavedResponse = { words: WordRowItem[] };

export default function Saved() {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();

  const q = useQuery({
    queryKey: ['saved'],
    queryFn: () => api<SavedResponse>('/saved'),
  });

  const items = (q.data?.words ?? []).map((w) => ({ ...w, saved: true }));

  const unsave = async (w: WordRowItem) => {
    try {
      await api(`/words/${w.id}/save`, { method: 'DELETE' });
      qc.invalidateQueries({ queryKey: ['saved'] });
      qc.invalidateQueries({ queryKey: ['words'] });
      toast.show('Removed from saved', 'info');
    } catch {
      toast.show('Could not update', 'error');
    }
  };

  const heroBg = scheme === 'dark' ? colors.surfaceSecondary : colors.brand;
  const heroFg = scheme === 'dark' ? colors.onSurface : colors.onBrand;
  const heroSub = scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.74)';

  return (
    <View style={styles.container}>
      <View style={[styles.navyHeader, { backgroundColor: heroBg, paddingTop: insets.top + 14 }]}>
        <View style={styles.topBar}>
          <AppText variant="overline" color={colors.accent}>Personal Library</AppText>
          <AppText variant="display" color={heroFg} accessibilityRole="header" style={{ marginTop: 2 }}>Saved</AppText>
          <AppText variant="body" color={heroSub} style={{ marginTop: 2 }}>
            {items.length > 0
              ? `${items.length} ${items.length === 1 ? 'word' : 'words'} kept to revisit`
              : "Words you've kept to revisit."}
          </AppText>
        </View>
      </View>

      <FlatList
        data={items}
        keyExtractor={(w) => w.id}
        style={styles.listView}
        contentContainerStyle={[
          styles.list,
          { paddingTop: 18, paddingBottom: items.length > 0 ? 96 : 24 },
        ]}
        ItemSeparatorComponent={() => <View style={{ height: 12 }} />}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={q.isRefetching} onRefresh={() => q.refetch()} tintColor={colors.brand} />
        }
        renderItem={({ item }) => (
          <WordRow
            item={item}
            onPress={() => router.push(`/word/${item.id}`)}
            onToggleSave={() => unsave(item)}
            trailing="save"
            testID={`saved-word-${item.id}`}
          />
        )}
        ListEmptyComponent={
          q.isLoading ? (
            <View style={{ gap: 12, paddingTop: 8 }}>
              {[0, 1, 2].map((i) => <Skeleton key={i} height={76} rounded={16} />)}
            </View>
          ) : q.isError ? (
            <EmptyState
              icon="alert-circle-outline"
              title="Couldn't load saved words"
              description="Please check your connection and try again."
              action={{ label: 'Retry', onPress: () => q.refetch(), testID: 'saved-retry' }}
            />
          ) : (
            <EmptyState
              icon="bookmark-outline"
              title="No saved words yet"
              description="Save words you want to remember and revisit. Everything you save shows up here, ready to practise."
              action={{
                label: 'Discover words',
                onPress: () => router.push('/(tabs)/discover'),
                testID: 'saved-empty-discover',
              }}
            />
          )
        }
      />

      {/* Sticky practice CTA */}
      {!q.isLoading && items.length > 0 ? (
        <View style={[styles.cta, { paddingBottom: 12 }]}>
          <Button
            testID="saved-practice-button"
            variant="accent"
            label={`Practise saved · ${items.length}`}
            icon="play"
            onPress={() => router.push('/session?source=saved')}
          />
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  navyHeader: {
    borderBottomLeftRadius: 24,
    borderBottomRightRadius: 24,
    paddingBottom: t.spacing.lg,
    ...t.shadow.md,
  },
  topBar: {
    paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  listView: { flex: 1 },
  list: {
    paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  cta: {
    position: 'absolute', left: 0, right: 0, bottom: 0,
    paddingHorizontal: t.layout.screenPadding, paddingTop: t.spacing.md,
    backgroundColor: t.colors.surface,
    borderTopWidth: 1, borderTopColor: t.colors.divider,
    ...t.shadow.md,
  },
}));
