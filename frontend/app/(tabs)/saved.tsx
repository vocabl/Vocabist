import React, { useState } from 'react';
import { Alert, Pressable, RefreshControl, ScrollView as RNScrollView, TextInput, View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { ScreenHeader } from '@/src/components/Screen';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { useDebouncedValue } from '@/src/hooks/useDebouncedValue';
import { ScrollView } from '@/src/components/Scrollable';
import {
  learningStatusLabel,
  type LibraryOverview,
  type PersonalCollection,
  type PersonalVocabEntry,
  type PersonalVocabTag,
} from '@/src/utils/personalVocab';

type HubSection = 'overview' | 'words' | 'collections' | 'tags' | 'discover';

type DiscoveryRec = {
  word_id: string;
  headword: string;
  simple_definition?: string;
  part_of_speech?: string;
  cefr?: string;
  reason: string;
  provenance: string;
};

const SECTIONS: { key: HubSection; label: string }[] = [
  { key: 'overview', label: 'Overview' },
  { key: 'words', label: 'My Words' },
  { key: 'collections', label: 'Collections' },
  { key: 'tags', label: 'Tags' },
  { key: 'discover', label: 'Discover' },
];

export default function PersonalVocabularyHome() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();

  const [section, setSection] = useState<HubSection>('overview');
  const [search, setSearch] = useState('');
  const [smartFolder, setSmartFolder] = useState<string | null>(null);
  const [tagFilter, setTagFilter] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [showArchivedCols, setShowArchivedCols] = useState(false);

  const [newWord, setNewWord] = useState('');
  const [newWordMeaning, setNewWordMeaning] = useState('');
  const [newColName, setNewColName] = useState('');
  const [newColKind, setNewColKind] = useState<'collection' | 'list'>('collection');
  const [newTagName, setNewTagName] = useState('');

  const overviewQ = useQuery({
    queryKey: ['library', 'overview'],
    queryFn: () => api<LibraryOverview>('/library/overview'),
  });

  const debouncedSearch = useDebouncedValue(search, 300);
  const wordsParams = new URLSearchParams();
  if (debouncedSearch.trim()) wordsParams.set('q', debouncedSearch.trim());
  if (smartFolder) wordsParams.set('smart_folder', smartFolder);
  if (tagFilter) wordsParams.set('tag_id', tagFilter);
  if (statusFilter) wordsParams.set('status', statusFilter);
  wordsParams.set('limit', '100');

  const wordsQ = useQuery({
    queryKey: ['library', 'words', debouncedSearch, smartFolder, tagFilter, statusFilter],
    queryFn: ({ signal }) => api<{ total: number; words: PersonalVocabEntry[] }>(`/library/words?${wordsParams.toString()}`, { signal }),
    enabled: section === 'words' || section === 'overview',
  });

  const colsQ = useQuery({
    queryKey: ['library', 'collections', showArchivedCols],
    queryFn: () => api<{ total: number; collections: PersonalCollection[] }>(`/library/collections?include_archived=${showArchivedCols ? 'true' : 'false'}`),
    enabled: section === 'collections' || section === 'overview',
  });

  const tagsQ = useQuery({
    queryKey: ['library', 'tags'],
    queryFn: () => api<{ total: number; tags: PersonalVocabTag[] }>('/library/tags'),
    enabled: section === 'tags' || section === 'words' || section === 'overview',
  });

  const discoverQ = useQuery({
    queryKey: ['library', 'discover'],
    queryFn: () => api<{ total: number; recommendations: DiscoveryRec[] }>('/library/discover?limit=16'),
    enabled: section === 'discover',
  });

  const invalidateLibrary = () => {
    qc.invalidateQueries({ queryKey: ['library'] });
    qc.invalidateQueries({ queryKey: ['saved'] });
  };

  const addManualWord = async () => {
    const hw = newWord.trim();
    if (!hw) return;
    try {
      const res = await api<{ duplicate: boolean }>('/library/words', {
        method: 'POST',
        body: { headword: hw, personal_meaning: newWordMeaning.trim() || undefined, source: 'manual' },
      });
      setNewWord('');
      setNewWordMeaning('');
      invalidateLibrary();
      toast.show(res.duplicate ? 'Already in your library' : 'Added to your library', res.duplicate ? 'info' : 'success');
    } catch {
      toast.show('Could not save word', 'error');
    }
  };

  const toggleFav = async (entry: PersonalVocabEntry) => {
    try {
      await api(`/library/words/${entry.id}`, {
        method: 'PATCH',
        body: { is_favourite: !entry.is_favourite },
      });
      invalidateLibrary();
    } catch {
      toast.show('Could not update favourite', 'error');
    }
  };

  const saveDiscovery = async (rec: DiscoveryRec) => {
    try {
      const res = await api<{ duplicate: boolean }>('/library/words', {
        method: 'POST',
        body: { word_id: rec.word_id, headword: rec.headword, source: 'discovery' },
      });
      invalidateLibrary();
      toast.show(res.duplicate ? 'Already saved' : `Saved "${rec.headword}"`, res.duplicate ? 'info' : 'success');
    } catch {
      toast.show('Could not save recommendation', 'error');
    }
  };

  const createCollection = async () => {
    const name = newColName.trim();
    if (!name) return;
    try {
      await api('/library/collections', {
        method: 'POST',
        body: { name, kind: newColKind },
      });
      setNewColName('');
      invalidateLibrary();
      toast.show(`Created ${newColKind}`, 'success');
    } catch {
      toast.show('Could not create collection', 'error');
    }
  };

  const createTag = async () => {
    const name = newTagName.trim();
    if (!name) return;
    try {
      const res = await api<{ duplicate: boolean }>('/library/tags', {
        method: 'POST',
        body: { name },
      });
      setNewTagName('');
      invalidateLibrary();
      toast.show(res.duplicate ? 'Tag already exists' : 'Tag created', res.duplicate ? 'info' : 'success');
    } catch {
      toast.show('Could not create tag', 'error');
    }
  };

  const deleteTag = (tag: PersonalVocabTag) => {
    Alert.alert('Delete tag?', `Remove "${tag.name}" from your library? Words will stay saved.`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          try {
            await api(`/library/tags/${tag.id}`, { method: 'DELETE' });
            if (tagFilter === tag.id) setTagFilter(null);
            invalidateLibrary();
            toast.show('Tag deleted', 'info');
          } catch {
            toast.show('Could not delete tag', 'error');
          }
        },
      },
    ]);
  };

  const ov = overviewQ.data;
  const maxGrowth = Math.max(1, ...(ov?.weekly_growth.map((w) => w.count) || [1]));

  return (
    <View style={[styles.container, { paddingTop: insets.top + 14 }]} testID="personal-vocab-home">
      <View style={styles.topBar}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1 }}>
            <ScreenHeader title="My Library" subtitle="Collect, organise, revise, and master vocabulary." />
          </View>
          <Pressable
            onPress={() => router.push('/offline' as Href)}
            style={styles.importBtn}
            accessibilityRole="button"
            accessibilityLabel="Offline packs and sync"
            testID="library-offline-button"
          >
            <Icon name="cloud-download-outline" size={18} color={colors.brand} />
          </Pressable>
          <Pressable
            onPress={() => router.push('/library/import' as Href)}
            style={styles.importBtn}
            accessibilityRole="button"
            accessibilityLabel="Import or export vocabulary"
            testID="library-import-button"
          >
            <Icon name="swap-vertical" size={18} color={colors.brand} />
            <AppText size={12} weight="medium" color={colors.brand}>Import</AppText>
          </Pressable>
        </View>

        <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.sectionRow}>
          {SECTIONS.map((s) => {
            const active = section === s.key;
            return (
              <Pressable
                key={s.key}
                onPress={() => setSection(s.key)}
                style={[styles.sectionPill, active && styles.sectionPillActive]}
                testID={`library-tab-${s.key}`}
              >
                <AppText size={13} weight="medium" color={active ? colors.surface : colors.onSurface}>
                  {s.label}
                </AppText>
              </Pressable>
            );
          })}
        </RNScrollView>
      </View>

      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={styles.body}
        refreshControl={
          <RefreshControl
            refreshing={overviewQ.isRefetching}
            onRefresh={() => {
              overviewQ.refetch();
              wordsQ.refetch();
              colsQ.refetch();
              tagsQ.refetch();
              if (section === 'discover') discoverQ.refetch();
            }}
            tintColor={colors.brand}
          />
        }
      >
        {section === 'overview' ? (
          overviewQ.isLoading ? (
            <View style={{ gap: 12 }}>
              <Skeleton height={110} rounded={16} />
              <Skeleton height={140} rounded={16} />
              <Skeleton height={120} rounded={16} />
            </View>
          ) : overviewQ.isError || !ov ? (
            <EmptyState
              icon="alert-circle-outline"
              title="Couldn't load your library"
              description="Please check your connection and try again."
              action={{ label: 'Retry', onPress: () => overviewQ.refetch(), testID: 'library-retry' }}
            />
          ) : (
            <View style={{ gap: 16 }}>
              {/* Primary honest stats */}
              <View style={styles.statsGrid}>
                <StatCard label="Saved" value={ov.counts.saved_words} colors={colors} styles={styles} />
                <StatCard label="Practised" value={ov.counts.practised_words} colors={colors} styles={styles} />
                <StatCard label="Reviewed" value={ov.counts.reviewed_words} colors={colors} styles={styles} />
                <StatCard label="Mastered" value={ov.counts.mastered_words} accent colors={colors} styles={styles} />
              </View>
              <AppText size={11} color={colors.muted}>
                Mastered counts come exclusively from FSRS-6. Saving or organising words never alters mastery.
              </AppText>

              {/* Suggested Next Action */}
              <View style={styles.card}>
                <AppText variant="overline" color={colors.accent}>Suggested next step</AppText>
                <AppText size={16} weight="semibold" color={colors.onSurface} style={{ marginTop: 4 }}>
                  {ov.suggested_next_action.label}
                </AppText>
                <View style={styles.actionRow}>
                  <Button
                    label="Start now"
                    icon="play"
                    size="md"
                    onPress={() => router.push(ov.suggested_next_action.href as Href)}
                    testID="library-next-action"
                  />
                  <Button
                    label="Ask Raman"
                    variant="secondary"
                    icon="chat-processing-outline"
                    size="md"
                    onPress={() => router.push('/raman?mode=revision' as Href)}
                    testID="library-ask-raman"
                  />
                </View>
              </View>

              {/* Smart Folders */}
              <View style={{ gap: 8 }}>
                <AppText variant="overline" color={colors.muted}>Smart Folders</AppText>
                <View style={styles.folderGrid}>
                  {ov.smart_folders.map((f) => (
                    <Pressable
                      key={f.id}
                      style={styles.folderCard}
                      onPress={() => {
                        setSmartFolder(f.id);
                        setTagFilter(null);
                        setStatusFilter(null);
                        setSection('words');
                      }}
                      testID={`smart-folder-${f.id}`}
                    >
                      <Icon name={f.icon as any} size={18} color={colors.accent} />
                      <AppText size={13} weight="semibold" color={colors.onSurface} numberOfLines={1}>
                        {f.name}
                      </AppText>
                      <AppText size={12} color={colors.muted}>{f.count} word{f.count === 1 ? '' : 's'}</AppText>
                    </Pressable>
                  ))}
                </View>
              </View>

              {/* Weekly Growth Visualisation */}
              {ov.weekly_growth.length > 0 ? (
                <View style={styles.card}>
                  <AppText variant="overline" color={colors.muted}>Weekly Vocabulary Growth</AppText>
                  <View style={styles.barChart}>
                    {ov.weekly_growth.map((w) => (
                      <View key={w.week} style={styles.barCol}>
                        <AppText size={10} color={colors.muted}>{w.count}</AppText>
                        <View
                          style={[
                            styles.barFill,
                            { height: Math.max(8, Math.round((w.count / maxGrowth) * 68)) },
                          ]}
                        />
                        <AppText size={9} color={colors.muted}>{w.week.slice(-3)}</AppText>
                      </View>
                    ))}
                  </View>
                </View>
              ) : null}

              {/* Recent Collections */}
              {ov.recently_updated_collections.length > 0 ? (
                <View style={{ gap: 8 }}>
                  <AppText variant="overline" color={colors.muted}>Recent Collections</AppText>
                  {ov.recently_updated_collections.map((c) => (
                    <Pressable
                      key={c.id}
                      style={styles.rowCard}
                      onPress={() => router.push(`/library/collection/${c.id}` as Href)}
                    >
                      <View style={{ flex: 1 }}>
                        <AppText size={15} weight="semibold" color={colors.onSurface}>{c.name}</AppText>
                        <AppText size={12} color={colors.muted}>
                          {c.word_count} words · {c.mastered_count} mastered · {c.due_count} due
                        </AppText>
                      </View>
                      <Icon name="chevron-right" size={20} color={colors.muted} />
                    </Pressable>
                  ))}
                </View>
              ) : null}

              {ov.counts.saved_words === 0 ? (
                <EmptyState
                  icon="bookmark-outline"
                  title="Your personal library is ready"
                  description="Save words from Discover, Raman, or Games, or paste a list using Import to start building collections."
                  action={{ label: 'Explore Discover', onPress: () => setSection('discover'), testID: 'library-empty-discover' }}
                />
              ) : null}
            </View>
          )
        ) : null}

        {section === 'words' ? (
          <View style={{ gap: 12 }}>
            <TextInput
              value={search}
              onChangeText={setSearch}
              placeholder="Search words, meanings, notes, synonyms, tags…"
              placeholderTextColor={colors.muted}
              style={styles.input}
              testID="library-search-input"
            />
            <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chipRow}>
              {smartFolder || tagFilter || statusFilter ? (
                <Pressable
                  onPress={() => { setSmartFolder(null); setTagFilter(null); setStatusFilter(null); }}
                  style={styles.clearChip}
                >
                  <AppText size={12} weight="medium" color={colors.brand}>Clear filters</AppText>
                </Pressable>
              ) : null}
              {(['due', 'learning', 'mastered', 'not_started'] as const).map((st) => {
                const active = statusFilter === st;
                return (
                  <Pressable
                    key={st}
                    onPress={() => setStatusFilter(active ? null : st)}
                    style={[styles.filterChip, active && styles.filterChipActive]}
                  >
                    <AppText size={12} color={active ? colors.surface : colors.onSurface}>
                      {learningStatusLabel(st)}
                    </AppText>
                  </Pressable>
                );
              })}
            </RNScrollView>

            {/* Quick manual add */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Quick Add Word</AppText>
              <View style={{ gap: 8, marginTop: 6 }}>
                <TextInput
                  value={newWord}
                  onChangeText={setNewWord}
                  placeholder="Word or phrase (e.g. ubiquitous)"
                  placeholderTextColor={colors.muted}
                  style={styles.input}
                  testID="library-add-word-input"
                />
                <TextInput
                  value={newWordMeaning}
                  onChangeText={setNewWordMeaning}
                  placeholder="Personal meaning (optional)"
                  placeholderTextColor={colors.muted}
                  style={styles.input}
                />
                <Button label="Save to library" icon="plus" size="md" onPress={addManualWord} testID="library-add-word-submit" />
              </View>
            </View>

            {wordsQ.isLoading ? (
              <Skeleton height={80} rounded={14} />
            ) : wordsQ.isError ? (
              <EmptyState
                testID="library-words-error"
                icon="alert-circle-outline"
                title="Couldn't load your words"
                description="Check your connection and try again."
                action={{ label: 'Retry', onPress: () => { void wordsQ.refetch(); } }}
              />
            ) : (wordsQ.data?.words.length || 0) === 0 ? (
              <EmptyState
                icon="book-open-outline"
                title="No matching words"
                description="Try clearing filters or save a new word above."
              />
            ) : (
              (wordsQ.data?.words || []).map((w) => (
                <Pressable
                  key={w.id}
                  style={styles.rowCard}
                  onPress={() => router.push(`/library/word/${w.id}` as Href)}
                  testID={`library-word-${w.id}`}
                >
                  <View style={{ flex: 1 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                      <AppText size={16} weight="semibold" color={colors.onSurface}>{w.headword}</AppText>
                      <View style={styles.statusBadge}>
                        <AppText size={10} weight="medium" color={colors.brand}>{learningStatusLabel(w.learning_status)}</AppText>
                      </View>
                    </View>
                    <AppText size={12} color={colors.muted} numberOfLines={2}>
                      {w.personal_meaning || w.canonical?.simple_definition || 'Tap to add your own meaning or notes.'}
                    </AppText>
                    {w.tags.length > 0 ? (
                      <AppText size={11} color={colors.accent} style={{ marginTop: 3 }}>
                        {w.tags.map((t) => `#${t.name}`).join(' · ')}
                      </AppText>
                    ) : null}
                  </View>
                  <Pressable onPress={() => toggleFav(w)} hitSlop={8} accessibilityLabel="Toggle favourite">
                    <Icon name={w.is_favourite ? 'star' : 'star-outline'} size={20} color={w.is_favourite ? colors.accent : colors.muted} />
                  </Pressable>
                </Pressable>
              ))
            )}
          </View>
        ) : null}

        {section === 'collections' ? (
          <View style={{ gap: 12 }}>
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Create Collection or List</AppText>
              <View style={{ gap: 8, marginTop: 6 }}>
                <TextInput
                  value={newColName}
                  onChangeText={setNewColName}
                  placeholder="e.g. My GRE Vocabulary, Difficult Words"
                  placeholderTextColor={colors.muted}
                  style={styles.input}
                  testID="library-new-collection-input"
                />
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  {(['collection', 'list'] as const).map((k) => (
                    <Pressable
                      key={k}
                      onPress={() => setNewColKind(k)}
                      style={[styles.filterChip, newColKind === k && styles.filterChipActive]}
                    >
                      <AppText size={12} color={newColKind === k ? colors.surface : colors.onSurface}>
                        {k === 'collection' ? 'Collection' : 'Custom List'}
                      </AppText>
                    </Pressable>
                  ))}
                </View>
                <Button label="Create" icon="folder-plus-outline" size="md" onPress={createCollection} testID="library-create-collection-btn" />
              </View>
            </View>

            <Pressable onPress={() => setShowArchivedCols((v) => !v)} style={styles.inlineToggle}>
              <AppText size={12} color={colors.brand}>
                {showArchivedCols ? 'Hide archived collections' : 'Show archived collections'}
              </AppText>
            </Pressable>

            {colsQ.isLoading ? (
              <View style={{ gap: 10 }}>
                <Skeleton height={68} rounded={14} />
                <Skeleton height={68} rounded={14} />
              </View>
            ) : colsQ.isError ? (
              <EmptyState
                icon="alert-circle-outline"
                title="Couldn't load collections"
                description="Check your connection and try again."
                action={{ label: 'Retry', onPress: () => colsQ.refetch() }}
              />
            ) : (colsQ.data?.collections.length || 0) === 0 ? (
              <EmptyState
                icon="folder-outline"
                title="No collections yet"
                description="Group saved words for exams, projects, or tricky distinctions."
              />
            ) : (
              (colsQ.data?.collections || []).map((c) => (
                <Pressable
                  key={c.id}
                  style={styles.rowCard}
                  onPress={() => router.push(`/library/collection/${c.id}` as Href)}
                  testID={`library-collection-${c.id}`}
                >
                  <View style={{ flex: 1 }}>
                    <AppText size={16} weight="semibold" color={colors.onSurface}>
                      {c.name} {c.is_archived ? '(Archived)' : ''}
                    </AppText>
                    <AppText size={12} color={colors.muted}>
                      {c.kind === 'list' ? 'List' : 'Collection'} · {c.word_count} words · {c.mastered_count} mastered · {c.due_count} due
                    </AppText>
                  </View>
                  <Icon name="chevron-right" size={20} color={colors.muted} />
                </Pressable>
              ))
            )}
          </View>
        ) : null}

        {section === 'tags' ? (
          <View style={{ gap: 12 }}>
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Create Tag</AppText>
              <View style={{ flexDirection: 'row', gap: 8, marginTop: 6 }}>
                <TextInput
                  value={newTagName}
                  onChangeText={setNewTagName}
                  placeholder="e.g. Academic, Confusing"
                  placeholderTextColor={colors.muted}
                  style={[styles.input, { flex: 1 }]}
                  testID="library-new-tag-input"
                />
                <Button label="Add" size="md" onPress={createTag} testID="library-create-tag-btn" />
              </View>
            </View>
            {tagsQ.isLoading ? (
              <View style={{ gap: 10 }}>
                <Skeleton height={60} rounded={14} />
                <Skeleton height={60} rounded={14} />
              </View>
            ) : tagsQ.isError ? (
              <EmptyState
                icon="alert-circle-outline"
                title="Couldn't load tags"
                description="Check your connection and try again."
                action={{ label: 'Retry', onPress: () => tagsQ.refetch() }}
              />
            ) : (tagsQ.data?.tags.length || 0) === 0 ? (
              <EmptyState icon="tag-outline" title="No tags yet" description="Create tags to cross-cut your saved vocabulary." />
            ) : (
              (tagsQ.data?.tags || []).map((t) => (
                <Pressable
                  key={t.id}
                  style={styles.rowCard}
                  onPress={() => { setTagFilter(t.id); setSmartFolder(null); setSection('words'); }}
                >
                  <View style={{ flex: 1 }}>
                    <AppText size={15} weight="semibold" color={colors.onSurface}>#{t.name}</AppText>
                    <AppText size={12} color={colors.muted}>{t.word_count || 0} words</AppText>
                  </View>
                  <Pressable onPress={() => deleteTag(t)} hitSlop={8} accessibilityLabel={`Delete tag ${t.name}`}>
                    <Icon name="trash-can-outline" size={18} color={colors.muted} />
                  </Pressable>
                </Pressable>
              ))
            )}
          </View>
        ) : null}

        {section === 'discover' ? (
          <View style={{ gap: 12 }}>
            <AppText size={13} color={colors.muted}>
              Canonical Vocabist words recommended from your saved vocabulary, level, and adaptive gaps. Not yet in your library.
            </AppText>
            {discoverQ.isLoading ? (
              <Skeleton height={80} rounded={14} />
            ) : discoverQ.isError ? (
              <EmptyState
                testID="library-discover-error"
                icon="alert-circle-outline"
                title="Couldn't load recommendations"
                description="Check your connection and try again."
                action={{ label: 'Retry', onPress: () => { void discoverQ.refetch(); } }}
              />
            ) : (discoverQ.data?.recommendations.length || 0) === 0 ? (
              <EmptyState icon="compass-outline" title="No new recommendations right now" description="Save more words or explore the Discover tab." />
            ) : (
              (discoverQ.data?.recommendations || []).map((rec) => (
                <View key={rec.word_id} style={styles.rowCard}>
                  <View style={{ flex: 1 }}>
                    <AppText size={16} weight="semibold" color={colors.onSurface}>
                      {rec.headword} {rec.cefr ? `· ${rec.cefr}` : ''}
                    </AppText>
                    <AppText size={12} color={colors.muted} numberOfLines={2}>{rec.simple_definition || ''}</AppText>
                    <AppText size={11} color={colors.accent} style={{ marginTop: 2 }}>{rec.reason}</AppText>
                  </View>
                  <Button label="Save" size="md" onPress={() => saveDiscovery(rec)} />
                </View>
              ))
            )}
          </View>
        ) : null}
      </ScrollView>
    </View>
  );
}

function StatCard({ label, value, accent, colors, styles }: { label: string; value: number; accent?: boolean; colors: any; styles: any }) {
  return (
    <View style={styles.statCard}>
      <AppText size={24} weight="semibold" color={accent ? colors.accent : colors.brand}>
        {value}
      </AppText>
      <AppText size={11} color={colors.muted}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  headerRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  importBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    paddingHorizontal: 12, paddingVertical: 8, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  sectionRow: { gap: 8, paddingTop: 10, paddingBottom: 8 },
  sectionPill: {
    paddingHorizontal: 14, paddingVertical: 7, borderRadius: 999,
    backgroundColor: t.colors.surfaceTertiary,
  },
  sectionPillActive: { backgroundColor: t.colors.brand },
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingTop: 8, paddingBottom: 32,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center', gap: 12,
  },
  statsGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  statCard: {
    width: '48%', padding: 14, borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary,
  },
  card: {
    padding: 16, borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary, gap: 6,
  },
  actionRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 6 },
  folderGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  folderCard: {
    width: '48%', padding: 14, borderRadius: t.radius.lg, gap: 4,
    backgroundColor: t.colors.surfaceTertiary,
  },
  barChart: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-around', height: 104, paddingTop: 8 },
  barCol: { alignItems: 'center', gap: 4 },
  barFill: { width: 18, borderRadius: 6, backgroundColor: t.colors.brand },
  rowCard: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    padding: 14, borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary,
  },
  input: {
    borderWidth: 1.5, borderColor: 'transparent', borderRadius: t.radius.lg,
    paddingHorizontal: 14, paddingVertical: 10,
    color: t.colors.onSurface, backgroundColor: t.colors.surfaceTertiary, fontSize: 14,
  },
  chipRow: { gap: 8, paddingVertical: 4 },
  filterChip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999,
    backgroundColor: t.colors.surfaceTertiary,
  },
  filterChipActive: { backgroundColor: t.colors.brand },
  clearChip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999,
    backgroundColor: t.stage.highlightBg,
  },
  statusBadge: {
    paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999,
    backgroundColor: t.colors.surface,
  },
  inlineToggle: { alignSelf: 'flex-start', paddingVertical: 4 },
}));
