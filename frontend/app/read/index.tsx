import React, { useCallback, useMemo, useState } from 'react';
import { View, Pressable } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { CefrBadge } from '@/src/components/CefrBadge';
import { SearchField } from '@/src/components/SearchField';
import { Skeleton } from '@/src/components/Skeleton';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import { storage } from '@/src/utils/storage';
import {
  continueReading, filterArticles, progressLabel, readingKey, recentlyRead, topicsWithArticles,
  type ReadingLog,
} from '@/src/utils/reading';
import { ScrollView } from '@/src/components/Scrollable';

type Article = { id: string; title: string; level: string; topic: string; minutes: number; excerpt: string; read?: boolean };
const LEVELS = ['All', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
type Recommended = { id: string; title: string; level: string; minutes: number; reasons: string[] };

export default function ReadList() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { user } = useAuth();
  const [level, setLevel] = useState('All');
  const [topic, setTopic] = useState<string | null>(null);
  const [search, setSearch] = useState('');

  // One request for every published article (a short list); filters are applied on the device.
  const q = useQuery({ queryKey: ['articles', 'all'], queryFn: () => api<{ articles: Article[] }>('/articles') });
  const recQ = useQuery({ queryKey: ['articles-recommended'], queryFn: () => api<{ articles: Recommended[] }>('/articles/recommended') });
  const topicsQ = useQuery({ queryKey: ['topics'], queryFn: () => api<{ topics: { slug: string; name: string }[] }>('/topics'),
    staleTime: 10 * 60_000 });

  const [log, setLog] = useState<ReadingLog | null>(null);
  useFocusEffect(useCallback(() => {
    storage.getJSON<ReadingLog>(readingKey(user?.user_id)).then(setLog).catch(() => setLog(null));
  }, [user?.user_id]));

  const all = useMemo(() => q.data?.articles ?? [], [q.data]);
  const topicName = (slug: string) => topicsQ.data?.topics.find((t) => t.slug === slug)?.name ?? slug;
  const topics = useMemo(() => topicsWithArticles(all), [all]);
  const shown = filterArticles(all, { level: level === 'All' ? null : level, topic, search });
  const filtering = level !== 'All' || !!topic || !!search.trim();
  const recommended = !filtering ? recQ.data?.articles ?? [] : [];
  const published = new Set(all.map((a) => a.id));
  // Only articles that are still published are offered again.
  const cont = continueReading(log);
  const contShown = cont && published.has(cont.id) && !filtering ? cont : null;
  const recent = !filtering ? recentlyRead(log).filter((e) => published.has(e.id)) : [];
  const clear = () => { setLevel('All'); setTopic(null); setSearch(''); };
  const offline = q.error instanceof ApiError && q.error.network;

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <View style={styles.header}>
        <Pressable testID="read-back" onPress={() => router.back()} hitSlop={10} accessibilityRole="button" accessibilityLabel="Back">
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
        <AppText weight="semibold" size={20}>Read & Learn</AppText>
        <View style={{ width: 28 }} />
      </View>
      <AppText size={14} color={colors.muted} style={styles.sub}>Tap any word while reading to learn and save it.</AppText>

      <SearchField testID="read-search" value={search} onChangeText={setSearch} onClear={() => setSearch('')}
        placeholder="Search articles" accessibilityLabel="Search articles" style={styles.search} />

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chipRow} style={styles.chipScroll}
        keyboardShouldPersistTaps="handled">
        {LEVELS.map((l) => (
          <Pressable key={l} testID={`read-level-${l}`} onPress={() => setLevel(l)} accessibilityRole="button"
            accessibilityState={{ selected: level === l }} accessibilityLabel={l === 'All' ? 'All levels' : `Level ${l}`}
            style={[styles.chip, level === l ? styles.chipActive : styles.chipInactive]}>
            <AppText weight="medium" size={14} color={level === l ? colors.onSurfaceInverse : colors.onSurfaceTertiary}>{l}</AppText>
          </Pressable>
        ))}
      </ScrollView>
      {topics.length > 1 ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chipRow} style={styles.chipScrollTight}
          keyboardShouldPersistTaps="handled" testID="read-topics">
          {topics.map((t) => (
            <Pressable key={t.slug} testID={`read-topic-${t.slug}`} onPress={() => setTopic(topic === t.slug ? null : t.slug)}
              accessibilityRole="button" accessibilityState={{ selected: topic === t.slug }}
              accessibilityLabel={`${topicName(t.slug)}, ${t.count} ${t.count === 1 ? 'article' : 'articles'}`}
              style={[styles.chip, topic === t.slug ? styles.chipActive : styles.chipInactive]}>
              <AppText weight="medium" size={14} color={topic === t.slug ? colors.onSurfaceInverse : colors.onSurfaceTertiary}>
                {`${topicName(t.slug)} · ${t.count}`}
              </AppText>
            </Pressable>
          ))}
        </ScrollView>
      ) : null}

      <ScrollView contentContainerStyle={[styles.list, { paddingBottom: insets.bottom + 24 }]} showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled">
        {contShown ? (
          <Card style={styles.continue} onPress={() => router.push(`/read/${contShown.id}`)} testID="read-continue"
            accessibilityLabel={`Continue reading ${contShown.title}, ${progressLabel(contShown)}`}>
            <AppText variant="overline" color={colors.brand}>Continue reading</AppText>
            <AppText weight="medium" size={17} style={{ marginTop: 6 }}>{contShown.title}</AppText>
            <View style={styles.track}><View style={[styles.fill, { width: `${Math.round(contShown.progress * 100)}%` }]} /></View>
            <AppText size={12} color={colors.muted} style={{ marginTop: 6 }}>{`${progressLabel(contShown)} · saved on this device`}</AppText>
          </Card>
        ) : null}
        {recent.length ? (
          <View style={{ gap: 6 }} testID="read-recent">
            <AppText weight="semibold" size={16}>Recently opened</AppText>
            {recent.map((e) => (
              <Pressable key={e.id} onPress={() => router.push(`/read/${e.id}`)} style={styles.recentRow} accessibilityRole="link"
                testID={`read-recent-${e.id}`}>
                <CefrBadge level={e.level} small />
                <AppText size={15} style={{ flex: 1 }} numberOfLines={1}>{e.title}</AppText>
                <AppText size={12} color={e.completed ? colors.success : colors.muted}>{progressLabel(e)}</AppText>
              </Pressable>
            ))}
          </View>
        ) : null}

        {recommended.length ? (
          <View style={{ gap: 10, marginBottom: 8 }} testID="read-recommended">
            <AppText weight="semibold" size={16}>Picked for you</AppText>
            {recommended.map((a) => (
              <Card key={a.id} style={styles.card} onPress={() => router.push(`/read/${a.id}`)} testID={`recommended-${a.id}`}>
                <View style={styles.cardTop}>
                  <CefrBadge level={a.level} small />
                  <AppText size={12} color={colors.muted}>{a.minutes} min</AppText>
                </View>
                <AppText weight="medium" size={17} style={{ marginTop: 8 }}>{a.title}</AppText>
                <AppText size={13} color={colors.onSurfaceTertiary} style={{ marginTop: 4 }}>{a.reasons.join(' · ')}</AppText>
              </Card>
            ))}
          </View>
        ) : null}
        {!q.isLoading && !q.isError ? (
          <AppText weight="semibold" size={16} testID="read-count">
            {filtering ? `${shown.length} ${shown.length === 1 ? 'article' : 'articles'}` : 'All articles'}
          </AppText>
        ) : null}

        {q.isLoading ? (
          <View style={{ gap: 12 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={110} rounded={20} />)}</View>
        ) : q.isError ? (
          <EmptyState testID="read-error" icon={offline ? 'wifi-off' : 'alert-circle-outline'}
            title={offline ? "You're offline" : "Couldn't load articles"}
            description="Check your connection, then try again."
            action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'read-retry' }} />
        ) : !shown.length ? (
          <EmptyState testID="read-empty" icon="book-open-page-variant-outline"
            title={all.length ? 'No articles match' : 'No articles yet'}
            description={all.length ? 'Try another level or topic, or clear the search.' : 'New articles will appear here when they are published.'}
            action={all.length ? { label: 'Show all articles', onPress: clear, testID: 'read-clear' } : undefined} />
        ) : (
          shown.map((a) => (
            <Card key={a.id} style={styles.card} onPress={() => router.push(`/read/${a.id}`)} testID={`article-${a.id}`}
              accessibilityLabel={`${a.title}. Level ${a.level}, ${a.minutes} minutes, ${topicName(a.topic)}${a.read ? ', read' : ''}`}>
              <View style={styles.cardTop}>
                <View style={styles.metaPill}>
                  <CefrBadge level={a.level} small />
                  <AppText size={12} color={colors.muted}>{topicName(a.topic)}</AppText>
                </View>
                <View style={styles.metaPill}><Icon name="clock-outline" size={13} color={colors.muted} /><AppText size={12} color={colors.muted}>{a.minutes} min</AppText></View>
                {a.read ? (
                  <View style={styles.metaPill} testID={`article-read-${a.id}`}><Icon name="check-circle-outline" size={13} color={colors.success} /><AppText size={12} color={colors.success}>Read</AppText></View>
                ) : null}
              </View>
              <AppText weight="medium" size={18} style={{ marginTop: 10 }}>{a.title}</AppText>
              <AppText size={14} color={colors.muted} style={{ marginTop: 4, lineHeight: 20 }}>{a.excerpt}</AppText>
            </Card>
          ))
        )}
      </ScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: t.spacing.lg },
  sub: { paddingHorizontal: t.spacing.lg, marginTop: t.spacing.sm },
  search: { marginHorizontal: t.spacing.lg, marginTop: t.spacing.md },
  chipScroll: { flexGrow: 0, marginTop: t.spacing.md },
  chipScrollTight: { flexGrow: 0, marginTop: t.spacing.sm },
  chipRow: { gap: t.spacing.sm, paddingHorizontal: t.spacing.lg },
  chip: { minHeight: 36, paddingHorizontal: t.spacing.lg, borderRadius: t.radius.pill, alignItems: 'center', justifyContent: 'center', borderWidth: 1, flexShrink: 0 },
  chipActive: { backgroundColor: t.colors.surfaceInverse, borderColor: t.colors.surfaceInverse },
  chipInactive: { backgroundColor: t.colors.surface, borderColor: t.colors.border },
  list: { paddingHorizontal: t.spacing.lg, paddingTop: t.spacing.lg, gap: 12 },
  card: {},
  continue: { borderColor: t.colors.accent },
  track: { height: 4, borderRadius: 2, backgroundColor: t.colors.divider, marginTop: 10, overflow: 'hidden' },
  fill: { height: 4, backgroundColor: t.colors.accent },
  recentRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 44 },
  cardTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6 },
  metaPill: { flexDirection: 'row', alignItems: 'center', gap: 5 },
}));
