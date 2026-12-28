import React, { useState } from 'react';
import { Alert, Pressable, TextInput, View } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';
import {
  COLLECTION_GAME_NAMES,
  learningStatusLabel,
  type GameEligibility,
  type PersonalCollection,
  type PersonalVocabEntry,
} from '@/src/utils/personalVocab';

export default function CollectionDetailScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();

  const [editing, setEditing] = useState(false);
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [addWordText, setAddWordText] = useState('');

  const q = useQuery({
    queryKey: ['library', 'collection', id],
    queryFn: () =>
      api<{ collection: PersonalCollection; words: PersonalVocabEntry[]; game_eligibility: GameEligibility[] }>(
        `/library/collections/${id}`,
      ),
    enabled: Boolean(id),
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['library'] });
  };

  const saveEdit = async () => {
    if (!name.trim()) return;
    try {
      await api(`/library/collections/${id}`, {
        method: 'PATCH',
        body: { name: name.trim(), description: desc.trim() },
      });
      setEditing(false);
      invalidate();
      toast.show('Collection updated', 'success');
    } catch {
      toast.show('Could not update collection', 'error');
    }
  };

  const addWord = async () => {
    const hw = addWordText.trim();
    if (!hw) return;
    try {
      await api('/library/words', {
        method: 'POST',
        body: { headword: hw, source: 'manual', collection_id: id },
      });
      setAddWordText('');
      invalidate();
      toast.show(`Added "${hw}"`, 'success');
    } catch {
      toast.show('Could not add word', 'error');
    }
  };

  const removeWord = async (entryId: string) => {
    try {
      await api(`/library/collections/${id}/items/${entryId}`, { method: 'DELETE' });
      invalidate();
    } catch {
      toast.show('Could not remove word', 'error');
    }
  };

  const moveItem = async (words: PersonalVocabEntry[], index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= words.length) return;
    const next = [...words];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    try {
      await api(`/library/collections/${id}/reorder`, {
        method: 'PUT',
        body: { ordered_entry_ids: next.map((w) => w.id) },
      });
      invalidate();
    } catch {
      toast.show('Could not reorder', 'error');
    }
  };

  const duplicateCol = async () => {
    try {
      const res = await api<{ collection: PersonalCollection }>(`/library/collections/${id}/duplicate`, { method: 'POST' });
      invalidate();
      toast.show('Collection duplicated', 'success');
      router.push(`/library/collection/${res.collection.id}` as Href);
    } catch {
      toast.show('Could not duplicate', 'error');
    }
  };

  const toggleArchive = async (col: PersonalCollection) => {
    try {
      await api(`/library/collections/${id}`, {
        method: 'PATCH',
        body: { is_archived: !col.is_archived },
      });
      invalidate();
      toast.show(col.is_archived ? 'Collection restored' : 'Collection archived', 'info');
    } catch {
      toast.show('Could not update archive state', 'error');
    }
  };

  const toggleShare = async (col: PersonalCollection) => {
    try {
      if (col.is_private) {
        const res = await api<{ share_token: string }>(`/library/collections/${id}/share`, {
          method: 'POST',
          body: { include_notes: false },
        });
        toast.show(`Read-only share enabled (${res.share_token.slice(0, 10)}…)`, 'success');
      } else {
        await api(`/library/collections/${id}/share`, { method: 'DELETE' });
        toast.show('Share link revoked', 'info');
      }
      invalidate();
    } catch {
      toast.show('Could not update sharing', 'error');
    }
  };

  const deleteCol = () => {
    Alert.alert('Delete collection?', 'Words inside this collection will remain in your personal library.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          try {
            await api(`/library/collections/${id}`, { method: 'DELETE' });
            invalidate();
            toast.show('Collection deleted', 'info');
            router.back();
          } catch {
            toast.show('Could not delete collection', 'error');
          }
        },
      },
    ]);
  };

  const col = q.data?.collection;
  const words = q.data?.words || [];
  const games = q.data?.game_eligibility || [];

  return (
    <View style={[styles.container, { paddingTop: insets.top + 12 }]} testID="collection-detail-screen">
      <View style={styles.topBar}>
        <Pressable onPress={() => router.back()} style={styles.backBtn} accessibilityLabel="Go back">
          <Icon name="arrow-left" size={22} color={colors.onSurface} />
        </Pressable>
        <AppText size={17} weight="semibold" color={colors.onSurface} style={{ flex: 1 }} numberOfLines={1}>
          {col?.name || 'Collection'}
        </AppText>
        {col ? (
          <Pressable
            onPress={() => {
              setName(col.name);
              setDesc(col.description || '');
              setEditing((v) => !v);
            }}
            accessibilityLabel="Edit collection"
          >
            <Icon name="pencil-outline" size={20} color={colors.brand} />
          </Pressable>
        ) : null}
      </View>

      <ScrollView contentContainerStyle={styles.body}>
        {q.isLoading ? (
          <Skeleton height={160} rounded={16} />
        ) : q.isError || !col ? (
          <EmptyState icon="alert-circle-outline" title="Collection not found" description="It may have been deleted." />
        ) : (
          <View style={{ gap: 14 }}>
            {editing ? (
              <View style={styles.card}>
                <TextInput value={name} onChangeText={setName} style={styles.input} placeholder="Collection name" placeholderTextColor={colors.muted} />
                <TextInput value={desc} onChangeText={setDesc} style={styles.input} placeholder="Description" placeholderTextColor={colors.muted} />
                <Button label="Save changes" size="md" onPress={saveEdit} />
              </View>
            ) : (
              <View style={styles.card}>
                <AppText size={13} color={colors.muted}>{col.description || 'Personal vocabulary collection'}</AppText>
                <AppText size={13} color={colors.onSurface}>
                  {col.word_count} words · {col.mastered_count} mastered · {col.due_count} due · {col.weak_count} difficult
                </AppText>
                <View style={styles.actionRow}>
                  <Button label="Study" icon="play" size="md" onPress={() => router.push('/session?source=saved' as Href)} />
                  <Button
                    label="Ask Raman"
                    variant="secondary"
                    icon="chat-processing-outline"
                    size="md"
                    onPress={() => router.push(`/raman?collection_id=${col.id}&mode=exam_prep` as Href)}
                    testID="collection-ask-raman"
                  />
                </View>
              </View>
            )}

            {/* Play a Game with this Collection */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.accent}>Play a Game</AppText>
              <View style={styles.gameGrid}>
                {games.map((g) => (
                  <Pressable
                    key={g.game_id}
                    disabled={!g.ready}
                    onPress={() => router.push(`/games/play/${g.game_id}?collection_id=${col.id}` as Href)}
                    style={[styles.gameTile, !g.ready && styles.gameTileDisabled]}
                    testID={`collection-game-${g.game_id}`}
                  >
                    <AppText size={13} weight="semibold" color={g.ready ? colors.brand : colors.muted}>
                      {COLLECTION_GAME_NAMES[g.game_id] || g.game_id}
                    </AppText>
                    <AppText size={10} color={colors.muted}>
                      {g.ready ? `${g.eligible_count} ready` : `Need ${g.min_required} (${g.eligible_count})`}
                    </AppText>
                  </Pressable>
                ))}
              </View>
            </View>

            {/* Add word directly */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Add Word</AppText>
              <View style={{ flexDirection: 'row', gap: 8, marginTop: 4 }}>
                <TextInput
                  value={addWordText}
                  onChangeText={setAddWordText}
                  placeholder="Enter word to add"
                  placeholderTextColor={colors.muted}
                  style={[styles.input, { flex: 1 }]}
                />
                <Button label="Add" size="md" onPress={addWord} />
              </View>
            </View>

            {/* Words list */}
            {words.length === 0 ? (
              <EmptyState icon="book-open-outline" title="No words in this collection" description="Add words above or from your personal library." />
            ) : (
              words.map((w, idx) => (
                <View key={w.id} style={styles.rowCard}>
                  <Pressable style={{ flex: 1 }} onPress={() => router.push(`/library/word/${w.id}` as Href)}>
                    <AppText size={15} weight="semibold" color={colors.onSurface}>{w.headword}</AppText>
                    <AppText size={12} color={colors.muted} numberOfLines={1}>
                      {learningStatusLabel(w.learning_status)} · {w.personal_meaning || w.canonical?.simple_definition || 'No meaning yet'}
                    </AppText>
                  </Pressable>
                  <View style={{ flexDirection: 'row', gap: 6 }}>
                    <Pressable onPress={() => moveItem(words, idx, -1)} disabled={idx === 0} hitSlop={6}>
                      <Icon name="arrow-up" size={18} color={idx === 0 ? colors.border : colors.muted} />
                    </Pressable>
                    <Pressable onPress={() => moveItem(words, idx, 1)} disabled={idx === words.length - 1} hitSlop={6}>
                      <Icon name="arrow-down" size={18} color={idx === words.length - 1 ? colors.border : colors.muted} />
                    </Pressable>
                    <Pressable onPress={() => removeWord(w.id)} hitSlop={6}>
                      <Icon name="close" size={18} color={colors.muted} />
                    </Pressable>
                  </View>
                </View>
              ))
            )}

            {/* Management actions */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Manage</AppText>
              <View style={styles.actionRow}>
                <Button label="Duplicate" variant="secondary" size="md" onPress={duplicateCol} />
                <Button label={col.is_archived ? 'Restore' : 'Archive'} variant="secondary" size="md" onPress={() => toggleArchive(col)} />
                <Button label={col.is_private ? 'Share (read-only)' : 'Revoke share'} variant="secondary" size="md" onPress={() => toggleShare(col)} />
                <Button label="Delete" variant="secondary" size="md" onPress={deleteCol} />
              </View>
              {!col.is_private && col.share_token ? (
                <AppText size={11} color={colors.muted} style={{ marginTop: 4 }}>
                  Read-only share token (notes hidden): {col.share_token}
                </AppText>
              ) : null}
            </View>
          </View>
        )}
      </ScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 10,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  backBtn: { padding: 4 },
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 32,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  card: {
    padding: 14, borderRadius: 14, gap: 8,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  actionRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  gameGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  gameTile: {
    width: '48%', padding: 10, borderRadius: 10,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
  gameTileDisabled: { opacity: 0.55 },
  rowCard: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    padding: 12, borderRadius: 12,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  input: {
    borderWidth: 1, borderColor: t.colors.border, borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 10,
    color: t.colors.onSurface, backgroundColor: t.colors.surface, fontSize: 14,
  },
}));
