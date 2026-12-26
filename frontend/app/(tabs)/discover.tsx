import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { pickedForYou, withoutIds, type Suggestion } from '@/src/utils/learning';
import { View, Pressable, RefreshControl, BackHandler, Keyboard } from 'react-native';
import { useRouter, useLocalSearchParams, useFocusEffect, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { SearchField } from '@/src/components/SearchField';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { WordRow, WordRowItem } from '@/src/components/WordRow';
import { CollectionTile, type Collection } from '@/src/components/learning/CollectionTile';
import { LevelGrid, type LevelInfo } from '@/src/components/learning/LevelGrid';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import { addRecentSearch, clearRecentSearches, loadRecentSearches } from '@/src/utils/recentSearches';
import { ScrollView, FlatList } from '@/src/components/Scrollable';
import { useEntitlement } from '@/src/hooks/useEntitlement';
import { CEFR_LEVELS, isCefrLevel, LEVEL_NAMES as CEFR_NAMES } from '@/src/utils/cefr';
import { examAvailability, openableExams, type ExamSummary } from '@/src/utils/exams';

/** The app's one CEFR list (src/utils/cefr.ts). */
const CEFR: readonly string[] = CEFR_LEVELS;
const levelName = (c: string) => (isCefrLevel(c) ? CEFR_NAMES[c] : c);
/** Other exams shown on Discover besides the learner's own; the rest are under "All exams". */
const DISCOVER_EXAMS = 3;
const PAGE_SIZE = 25;
const SEARCH_DEBOUNCE_MS = 350;
/** From this length the server also matches by meaning (published words only). */
const MEANING_MIN_LENGTH = 3;

type WordsResponse = { words: WordRowItem[]; total: number; offset: number; limit: number };
type HybridResponse = {
  words: (WordRowItem & { progress_status?: string })[];
  total: number;
  search_types?: string[];
};
type Overview = {
  levels: LevelInfo[];
  student_level: string | null;
  topic_progress: Record<string, { practised: number; mastered: number }>;
  continue_topic: { slug: string; name: string; practised: number; total: number } | null;
  active_exam: { slug: string; name: string; word_count: number; practised: number } | null;
  recommended: { reason: string | null; words: WordRowItem[] };
  /** Newer APIs: personal suggestions, each with the reason it was picked. */
  suggestions?: Suggestion[];
};

function levelFromParam(v: string | string[] | undefined): string | undefined {
  const lvl = v ? String(Array.isArray(v) ? v[0] : v).toUpperCase() : undefined;
  return lvl && CEFR.includes(lvl) ? lvl : undefined;
}

export default function Discover() {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const go = (href: string) => router.push(href as Href);

  // ---- filters -------------------------------------------------------------
  const params = useLocalSearchParams<{ q?: string; level?: string; t?: string }>();
  const [search, setSearch] = useState(() => (params.q ? String(params.q) : ''));
  const [debounced, setDebounced] = useState(search);
  const [cefr, setCefr] = useState<string | null>(() => levelFromParam(params.level) ?? null);

  // Adopt new ?q= / ?level= links (from Home or word pages) during render, no effect needed.
  const linkKey = `${params.q ?? ''}|${params.level ?? ''}|${params.t ?? ''}`;
  const [seenLink, setSeenLink] = useState(linkKey);
  if (linkKey !== seenLink) {
    setSeenLink(linkKey);
    if (params.q !== undefined) { setSearch(String(params.q)); setDebounced(String(params.q)); }
    if (params.level !== undefined) setCefr(levelFromParam(params.level) ?? null);
  }

  useEffect(() => {
    const t = setTimeout(() => setDebounced(search), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [search]);

  const term = debounced.trim();
  const filtering = term.length > 0 || cefr !== null;
  const meaningSearch = term.length >= MEANING_MIN_LENGTH;

  const clearAll = useCallback(() => { setSearch(''); setDebounced(''); setCefr(null); }, []);

  // Android back while a filter is open returns to the Discover overview first.
  useFocusEffect(
    useCallback(() => {
      const sub = BackHandler.addEventListener('hardwareBackPress', () => {
        if (!filtering) return false;
        clearAll();
        return true;
      });
      return () => sub.remove();
    }, [filtering, clearAll]),
  );

  // ---- recent searches (this device only) ---------------------------------
  const [recent, setRecent] = useState<string[]>([]);
  useEffect(() => { loadRecentSearches().then(setRecent); }, []);
  const remember = (q: string) => { if (q.trim().length >= 2) addRecentSearch(q).then(setRecent); };

  // ---- data ---------------------------------------------------------------
  const overviewQ = useQuery({ queryKey: ['discover-overview'], queryFn: () => api<Overview>('/discover/overview'), staleTime: 5 * 60_000 });
  const topicsQ = useQuery({ queryKey: ['topics'], queryFn: () => api<{ topics: Collection[] }>('/topics'), staleTime: 10 * 60_000 });
  const examsQ = useQuery({ queryKey: ['exams'], queryFn: () => api<{ exams: ExamSummary[] }>('/exams'), staleTime: 10 * 60_000 });
  const lockedExams = useEntitlement().limits?.locked_exams;

  const meaningQ = useQuery({
    queryKey: ['hybrid-search', term, cefr],
    queryFn: () => {
      const sp = new URLSearchParams({ q: term, limit: String(PAGE_SIZE) });
      if (cefr) sp.set('cefr', cefr);
      return api<HybridResponse>(`/search/hybrid?${sp.toString()}`);
    },
    enabled: meaningSearch,
    staleTime: 30_000,
  });

  const listQ = useInfiniteQuery({
    queryKey: ['words', term, cefr],
    queryFn: ({ pageParam }) => {
      const sp = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(pageParam) });
      if (term) sp.set('search', term);
      if (cefr) sp.set('cefr', cefr);
      return api<WordsResponse>(`/words?${sp.toString()}`);
    },
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.words.length, 0);
      return loaded < last.total && last.words.length > 0 ? loaded : undefined;
    },
    enabled: filtering && !meaningSearch,
    staleTime: 60_000,
  });

  // Optimistic save state, layered over server data.
  const [savedOverride, setSavedOverride] = useState<Record<string, boolean>>({});
  const withSaved = useCallback(
    (w: WordRowItem & { progress_status?: string }): WordRowItem => ({
      ...w,
      status: w.status ?? w.progress_status ?? null,
      saved: savedOverride[w.id] ?? w.saved,
    }),
    [savedOverride],
  );

  const results: WordRowItem[] = useMemo(() => {
    if (!filtering) return [];
    if (meaningSearch) return (meaningQ.data?.words ?? []).map(withSaved);
    const seen = new Set<string>();
    const out: WordRowItem[] = [];
    for (const page of listQ.data?.pages ?? []) {
      for (const w of page.words) if (!seen.has(w.id)) { seen.add(w.id); out.push(withSaved(w)); }
    }
    return out;
  }, [filtering, meaningSearch, meaningQ.data, listQ.data, withSaved]);

  const total = meaningSearch ? (meaningQ.data?.total ?? 0) : (listQ.data?.pages[0]?.total ?? 0);
  const resultsLoading = meaningSearch ? meaningQ.isLoading : listQ.isLoading;
  const resultsError = meaningSearch ? meaningQ.error : listQ.error;
  const retryResults = () => (meaningSearch ? meaningQ.refetch() : listQ.refetch());
  const includesMeaning = (meaningQ.data?.search_types ?? []).includes('semantic');

  const toggleSave = async (w: WordRowItem) => {
    const next = !w.saved;
    setSavedOverride((m) => ({ ...m, [w.id]: next }));
    try {
      await api(`/words/${w.id}/save`, { method: next ? 'POST' : 'DELETE' });
      if (next) toast.show('Saved to your words', 'success');
      qc.invalidateQueries({ queryKey: ['saved'] });
      qc.invalidateQueries({ queryKey: ['discover-overview'] });
    } catch {
      setSavedOverride((m) => ({ ...m, [w.id]: !next }));
      toast.show('Could not update', 'error');
    }
  };

  const openWord = (w: WordRowItem) => {
    if (term) remember(term);
    go(`/word/${w.id}`);
  };

  // ---- derived browse data ------------------------------------------------
  const ov = overviewQ.data;
  const picked = pickedForYou(ov?.suggestions);
  const recommended = withoutIds(ov?.recommended.words ?? [], picked);
  const levels: LevelInfo[] = ov?.levels ?? CEFR.map((c) => ({ cefr: c, name: levelName(c), word_count: null }));
  const topics = useMemo(
    () => (topicsQ.data?.topics ?? []).filter((t) => t.word_count > 0).sort((a, b) => b.word_count - a.word_count),
    [topicsQ.data],
  );
  const levelCount = cefr ? levels.find((l) => l.cefr === cefr)?.word_count ?? null : null;

  const resultsTitle = (() => {
    if (term && cefr) return `"${term}" in ${cefr}`;
    if (term) return `Results for "${term}"`;
    return `${cefr} · ${levelName(cefr!)}`;
  })();
  const resultsSub = resultsLoading
    ? 'Searching…'
    : resultsError
    ? ''
    : term
    ? `${total} ${total === 1 ? 'word' : 'words'}${includesMeaning ? ', including words with a similar meaning' : ''}`
    : `${levelCount ?? total} published ${(levelCount ?? total) === 1 ? 'word' : 'words'}`;

  const heroBg = scheme === 'dark' ? colors.surfaceSecondary : colors.brand;
  const heroFg = scheme === 'dark' ? colors.onSurface : colors.onBrand;
  const heroSub = scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.75)';

  // ---- header (fixed) -----------------------------------------------------
  const header = (
    <View style={[styles.headerWrap, { backgroundColor: heroBg, paddingTop: insets.top + 14 }]}>
      <View style={styles.headerInner}>
        <AppText variant="display" color={heroFg} accessibilityRole="header">Discover</AppText>
        {!filtering ? (
          <AppText variant="body" color={heroSub} style={{ marginTop: 2 }}>Find your next word to learn</AppText>
        ) : null}
        <SearchField
          testID="search-input"
          value={search}
          onChangeText={setSearch}
          onSubmit={() => { setDebounced(search); remember(search); }}
          onClear={() => { setSearch(''); setDebounced(''); }}
          placeholder="Search a word or its meaning"
          accessibilityLabel="Search vocabulary"
          style={{ marginTop: 14 }}
        />
        {filtering ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            keyboardShouldPersistTaps="handled"
            style={styles.filterRail}
            contentContainerStyle={styles.filterRow}
            testID="level-filter-row"
          >
            <Chip label="All levels" selected={cefr === null} onPress={() => setCefr(null)} testID="cefr-chip-All" />
            {CEFR.map((c) => (
              <Chip
                key={c}
                label={c}
                selected={cefr === c}
                onPress={() => setCefr(cefr === c ? null : c)}
                accessibilityLabel={`Level ${c}, ${levelName(c)}`}
                testID={`cefr-chip-${c}`}
              />
            ))}
          </ScrollView>
        ) : null}
      </View>
    </View>
  );

  // ---- results mode -------------------------------------------------------
  if (filtering) {
    const offline = resultsError instanceof ApiError && resultsError.network;
    return (
      <View style={styles.container} testID="discover-screen">
        {header}
        <FlatList
          data={results}
          keyExtractor={(w) => w.id}
          style={{ flex: 1 }}
          contentContainerStyle={styles.list}
          keyboardShouldPersistTaps="handled"
          onScrollBeginDrag={Keyboard.dismiss}
          ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
          showsVerticalScrollIndicator={false}
          refreshControl={
            <RefreshControl
              refreshing={meaningSearch ? meaningQ.isRefetching : listQ.isRefetching && !listQ.isFetchingNextPage}
              onRefresh={retryResults}
              tintColor={colors.brand}
              colors={[colors.brand]}
            />
          }
          ListHeaderComponent={
            <View style={styles.resultsHead}>
              <View style={{ flex: 1 }}>
                <AppText variant="heading" numberOfLines={2}>{resultsTitle}</AppText>
                {resultsSub ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{resultsSub}</AppText> : null}
              </View>
              <Pressable onPress={clearAll} hitSlop={8} accessibilityRole="button" style={styles.textAction} testID="discover-back-to-browse">
                <AppText variant="label" color={colors.brand}>Clear</AppText>
              </Pressable>
            </View>
          }
          renderItem={({ item }) => (
            <WordRow item={item} onPress={() => openWord(item)} onToggleSave={() => toggleSave(item)} trailing="save" testID={`word-row-${item.id}`} />
          )}
          ListFooterComponent={
            listQ.isFetchingNextPage ? (
              <View style={{ paddingTop: 10, gap: 10 }}><Skeleton height={72} rounded={20} /></View>
            ) : !meaningSearch && listQ.hasNextPage ? (
              <Button
                testID="discover-load-more"
                label={`Show more · ${total - results.length} left`}
                variant="secondary"
                onPress={() => listQ.fetchNextPage()}
                style={{ marginTop: 12 }}
              />
            ) : results.length > 0 ? (
              <AppText variant="caption" color={colors.muted} style={styles.endOfList}>
                {meaningSearch ? 'These are the closest matches.' : "That's every word here."}
              </AppText>
            ) : null
          }
          ListEmptyComponent={
            resultsLoading ? (
              <View style={{ gap: 10 }}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} height={72} rounded={20} />)}</View>
            ) : resultsError ? (
              <EmptyState
                icon={offline ? 'wifi-off' : 'alert-circle-outline'}
                title={offline ? "You're offline" : "Couldn't load words"}
                description={offline ? 'Check your connection and try again.' : 'Please try again in a moment.'}
                action={{ label: 'Try again', onPress: retryResults, testID: 'discover-retry' }}
              />
            ) : (
              <EmptyState
                icon="magnify-close"
                title={term ? `No words match "${term}"` : 'No words at this level yet'}
                description={
                  term && cefr
                    ? `Nothing in ${cefr}. Try all levels or check the spelling.`
                    : term
                    ? 'Check the spelling, or describe the meaning in a few words.'
                    : 'Try another level.'
                }
                action={
                  term && cefr
                    ? { label: 'Search all levels', onPress: () => setCefr(null), testID: 'discover-all-levels' }
                    : { label: 'Back to Discover', onPress: clearAll, testID: 'discover-clear-filters' }
                }
              />
            )
          }
        />
      </View>
    );
  }

  // ---- browse mode --------------------------------------------------------
  const ovFailed = overviewQ.isError && !ov;
  const otherExams = openableExams(examsQ.data?.exams).filter((e) => e.slug !== ov?.active_exam?.slug).slice(0, DISCOVER_EXAMS);
  const allFailed = ovFailed && topicsQ.isError;
  const offlineAll = allFailed && overviewQ.error instanceof ApiError && overviewQ.error.network;

  return (
    <View style={styles.container} testID="discover-screen">
      {header}
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={styles.browse}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
        onScrollBeginDrag={Keyboard.dismiss}
        refreshControl={
          <RefreshControl
            refreshing={overviewQ.isRefetching || topicsQ.isRefetching}
            onRefresh={() => { overviewQ.refetch(); topicsQ.refetch(); }}
            tintColor={colors.brand}
            colors={[colors.brand]}
          />
        }
      >
        {recent.length ? (
          <View style={styles.recent} testID="recent-searches">
            <View style={styles.recentHead}>
              <AppText variant="label" color={colors.onSurfaceTertiary}>Recent searches</AppText>
              <Pressable
                onPress={() => { clearRecentSearches(); setRecent([]); }}
                hitSlop={8}
                accessibilityRole="button"
                accessibilityLabel="Clear recent searches"
                style={styles.inlineAction}
              >
                <AppText variant="caption" color={colors.muted}>Clear</AppText>
              </Pressable>
            </View>
            <View style={styles.wrapRow}>
              {recent.map((r) => (
                <Chip key={r} label={r} onPress={() => { setSearch(r); setDebounced(r); }} accessibilityLabel={`Search ${r} again`} testID={`recent-${r}`} />
              ))}
            </View>
          </View>
        ) : null}

        {allFailed ? (
          <EmptyState
            testID="discover-offline"
            icon={offlineAll ? 'wifi-off' : 'alert-circle-outline'}
            title={offlineAll ? "You're offline" : "Couldn't load Discover"}
            description={offlineAll ? "Vocabist can't reach the server. Check your connection, then try again." : 'Please try again in a moment.'}
            action={{ label: 'Try again', onPress: () => { overviewQ.refetch(); topicsQ.refetch(); }, testID: 'discover-retry-all' }}
          />
        ) : (
          <>
            {/* C. Browse by level */}
            <View style={styles.sectionFirst}>
              <SectionHeader
                title="Browse by level"
                subtitle={ov?.student_level ? `Your level is ${ov.student_level}` : 'From first words to advanced English'}
              />
              {overviewQ.isLoading ? (
                <Skeleton height={184} rounded={12} />
              ) : (
                <LevelGrid levels={levels} onSelect={(c) => setCefr(c)} testID="level-grid" />
              )}
              {ovFailed ? (
                <InlineNotice style={{ marginTop: 10 }} message="Word counts are unavailable right now." action={{ label: 'Retry', onPress: () => overviewQ.refetch() }} />
              ) : null}
            </View>

            {/* D. Explore topics */}
            <View style={styles.section}>
              <SectionHeader title="Explore topics" subtitle="Vocabulary grouped by subject" />
              {ov?.continue_topic ? (
                <ListRow
                  testID="continue-topic"
                  icon="play"
                  eyebrow="Keep going"
                  title={ov.continue_topic.name}
                  subtitle={`${ov.continue_topic.practised} of ${ov.continue_topic.total} words practised`}
                  onPress={() => go(`/topic/${ov.continue_topic!.slug}`)}
                  style={{ marginBottom: 12 }}
                />
              ) : null}
              {topicsQ.isLoading ? (
                <View style={styles.grid}>
                  {[0, 1, 2, 3].map((i) => <Skeleton key={i} width="48%" height={168} rounded={20} />)}
                </View>
              ) : topicsQ.isError ? (
                <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
              ) : topics.length === 0 ? (
                <AppText variant="caption" color={colors.muted}>Topics will appear here once vocabulary is published.</AppText>
              ) : (
                <View style={styles.grid} testID="topic-grid">
                  {topics.map((t, idx) => (
                    <CollectionTile
                      key={t.slug}
                      item={t}
                      surface={(['navy', 'sand', 'gold', 'sand'] as const)[idx % 4]}
                      practised={ov?.topic_progress[t.slug]?.practised}
                      onPress={() => go(`/topic/${t.slug}`)}
                      style={styles.gridItem}
                      testID={`topic-${t.slug}`}
                    />
                  ))}
                </View>
              )}
            </View>

            {/* E. Exam vocabulary: the student's own exam only */}
            {ov ? (
              <View style={styles.section}>
                <SectionHeader
                  title="Exam vocabulary"
                  subtitle="Word lists for English tests"
                  action={{ label: 'All exams', onPress: () => go('/exams'), testID: 'discover-all-exams' }}
                />
                {ov.active_exam ? (
                  <Pressable
                    testID={`discover-exam-${ov.active_exam.slug}`}
                    onPress={() => go(`/exam/${ov.active_exam!.slug}`)}
                    accessibilityRole="button"
                    accessibilityLabel={`${ov.active_exam.name} vocabulary, ${ov.active_exam.practised} of ${ov.active_exam.word_count} words practised`}
                    style={({ pressed }) => [styles.examCard, pressed && styles.pressed]}
                  >
                    <View style={styles.examTop}>
                      <View style={styles.examBadge}>
                        <Icon name="school-outline" size={20} color={colors.brand} />
                      </View>
                      <View style={{ flex: 1 }}>
                        <AppText variant="overline" color={colors.muted}>Your exam</AppText>
                        <AppText variant="bodyStrong">{ov.active_exam.name} vocabulary</AppText>
                      </View>
                      <Icon name="chevron-right" size={22} color={colors.muted} />
                    </View>
                    <ProgressBar
                      value={ov.active_exam.word_count ? ov.active_exam.practised / ov.active_exam.word_count : 0}
                      style={{ marginTop: 14 }}
                      accessibilityLabel={`${ov.active_exam.practised} of ${ov.active_exam.word_count} words practised`}
                    />
                    <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
                      {ov.active_exam.practised} of {ov.active_exam.word_count} words practised
                    </AppText>
                  </Pressable>
                ) : null}
                {/* Only exams with published words; each says if it is part of Pro. */}
                {examsQ.data && otherExams.length ? (
                  <View style={{ gap: 10, marginTop: ov.active_exam ? 12 : 0 }} testID="discover-exams">
                    {otherExams.map((e) => (
                      <ListRow key={e.slug} testID={`discover-exam-row-${e.slug}`} icon="school-outline" tone="neutral"
                        title={e.name} subtitle={examAvailability(e, lockedExams).label} onPress={() => go(`/exam/${e.slug}`)} />
                    ))}
                  </View>
                ) : examsQ.data && !ov.active_exam ? (
                  <AppText variant="caption" color={colors.muted} testID="discover-exams-empty">Exam word lists are on the way.</AppText>
                ) : examsQ.isError && !ov.active_exam ? (
                  <ListRow
                    testID="discover-exams-entry"
                    icon="school-outline"
                    tone="neutral"
                    title="Preparing for an exam?"
                    subtitle="Choose your exam to see its word list"
                    onPress={() => go('/exams')}
                  />
                ) : null}
              </View>
            ) : null}

            {/* F1. Picked for you: connected to their words or from articles they read */}
            {ov && picked.length ? (
              <View style={styles.section}>
                <SectionHeader title="Picked for you" subtitle="Based on words you practised, saved or read" />
                <View style={{ gap: 12 }} testID="picked-words">
                  {picked.map((w) => (
                    <View key={w.id} style={{ gap: 6 }}>
                      <WordRow
                        item={withSaved(w)}
                        onPress={() => go(`/word/${w.id}`)}
                        onToggleSave={() => toggleSave(withSaved(w))}
                        trailing="save"
                        testID={`picked-${w.id}`}
                      />
                      {w.reason ? (
                        <View style={styles.reasonPill}>
                          <Icon name="star-four-points" size={13} color={colors.accent} />
                          <AppText variant="caption" color={colors.onWarningSoft} style={{ flex: 1 }} testID={`picked-reason-${w.id}`}>
                            {w.reason}
                          </AppText>
                        </View>
                      ) : null}
                    </View>
                  ))}
                </View>
              </View>
            ) : null}

            {/* F2. Recommended for you (from level, exam and progress) */}
            {ov && recommended.length ? (
              <View style={styles.section}>
                <SectionHeader title="Recommended for you" subtitle={ov.recommended.reason ?? undefined} />
                <View style={{ gap: 10 }} testID="recommended-words">
                  {recommended.map((w) => (
                    <WordRow
                      key={w.id}
                      item={withSaved(w)}
                      onPress={() => go(`/word/${w.id}`)}
                      onToggleSave={() => toggleSave(withSaved(w))}
                      trailing="save"
                      testID={`recommended-${w.id}`}
                    />
                  ))}
                </View>
              </View>
            ) : null}
          </>
        )}
      </ScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  headerWrap: {
    borderBottomLeftRadius: 24,
    borderBottomRightRadius: 24,
    paddingBottom: t.spacing.lg,
    ...t.shadow.md,
  },
  headerInner: { paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
  filterRail: { marginTop: t.spacing.md, marginHorizontal: -t.layout.screenPadding },
  filterRow: { gap: t.spacing.sm, paddingHorizontal: t.layout.screenPadding },
  list: {
    paddingHorizontal: t.layout.screenPadding, paddingTop: t.spacing.lg, paddingBottom: t.spacing.xxl,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  browse: {
    paddingHorizontal: t.layout.screenPadding, paddingTop: t.spacing.lg, paddingBottom: t.spacing.xxl,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  resultsHead: { flexDirection: 'row', alignItems: 'flex-start', gap: t.spacing.md, marginBottom: t.spacing.md },
  textAction: { minHeight: t.layout.minTouch, justifyContent: 'center', paddingLeft: t.spacing.sm, marginTop: -10 },
  inlineAction: { minHeight: t.layout.minTouch, justifyContent: 'center', paddingLeft: t.spacing.sm },
  endOfList: { textAlign: 'center', paddingVertical: t.spacing.lg },
  recent: { marginBottom: t.spacing.md },
  recentHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  wrapRow: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  sectionFirst: { marginTop: t.spacing.sm },
  section: { marginTop: t.layout.sectionGap },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.md },
  gridItem: { flexBasis: '47%', maxWidth: '48.5%', flexGrow: 1 },
  examCard: {
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  examTop: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  examBadge: { width: 44, height: 44, borderRadius: t.radius.md, backgroundColor: t.colors.brandTertiary, alignItems: 'center', justifyContent: 'center' },
  reasonPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    alignSelf: 'flex-start',
    backgroundColor: t.colors.warningSoft,
    borderRadius: t.radius.sm,
    paddingHorizontal: t.spacing.sm,
    paddingVertical: 4,
  },
  pressed: { backgroundColor: t.colors.surfaceTertiary },
}));
