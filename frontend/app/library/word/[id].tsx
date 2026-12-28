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
  learningStatusLabel,
  type PersonalCollection,
  type PersonalVocabEntry,
  type PersonalVocabTag,
} from '@/src/utils/personalVocab';

export default function PersonalWordDetailScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();

  const q = useQuery({
    queryKey: ['library', 'word', id],
    queryFn: () => api<{ entry: PersonalVocabEntry }>(`/library/words/${id}`),
    enabled: Boolean(id),
  });
  const tagsQ = useQuery({
    queryKey: ['library', 'tags'],
    queryFn: () => api<{ tags: PersonalVocabTag[] }>('/library/tags'),
  });
  const colsQ = useQuery({
    queryKey: ['library', 'collections'],
    queryFn: () => api<{ collections: PersonalCollection[] }>('/library/collections'),
  });

  const entry = q.data?.entry;
  const [meaning, setMeaning] = useState<string | null>(null);
  const [notes, setNotes] = useState<string | null>(null);
  const [example, setExample] = useState<string | null>(null);
  const [mnemonic, setMnemonic] = useState<string | null>(null);

  const curMeaning = meaning ?? entry?.personal_meaning ?? '';
  const curNotes = notes ?? entry?.personal_notes ?? '';
  const curExample = example ?? entry?.personal_example ?? '';
  const curMnemonic = mnemonic ?? entry?.mnemonic ?? '';

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['library'] });
  };

  const saveNotes = async () => {
    if (!entry) return;
    try {
      await api(`/library/words/${entry.id}`, {
        method: 'PATCH',
        body: {
          personal_meaning: curMeaning,
          personal_notes: curNotes,
          personal_example: curExample,
          mnemonic: curMnemonic,
        },
      });
      setMeaning(null);
      setNotes(null);
      setExample(null);
      setMnemonic(null);
      invalidate();
      toast.show('Personal notes saved', 'success');
    } catch {
      toast.show('Could not save notes', 'error');
    }
  };

  const toggleTag = async (tagId: string, attached: boolean) => {
    if (!entry) return;
    try {
      if (attached) {
        await api(`/library/words/${entry.id}/tags/${tagId}`, { method: 'DELETE' });
      } else {
        await api(`/library/words/${entry.id}/tags`, { method: 'POST', body: { tag_id: tagId } });
      }
      invalidate();
    } catch {
      toast.show('Could not update tag', 'error');
    }
  };

  const toggleCollection = async (cid: string, member: boolean) => {
    if (!entry) return;
    try {
      if (member) {
        await api(`/library/collections/${cid}/items/${entry.id}`, { method: 'DELETE' });
      } else {
        await api(`/library/collections/${cid}/items`, { method: 'POST', body: { entry_id: entry.id } });
      }
      invalidate();
    } catch {
      toast.show('Could not update collection', 'error');
    }
  };

  const removeEntry = () => {
    if (!entry) return;
    Alert.alert('Remove word?', `Remove "${entry.headword}" from your personal library?`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Remove',
        style: 'destructive',
        onPress: async () => {
          try {
            await api(`/library/words/${entry.id}`, { method: 'DELETE' });
            invalidate();
            toast.show('Removed from library', 'info');
            router.back();
          } catch {
            toast.show('Could not remove word', 'error');
          }
        },
      },
    ]);
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 12 }]} testID="personal-word-detail">
      <View style={styles.topBar}>
        <Pressable onPress={() => router.back()} style={{ padding: 4 }} accessibilityLabel="Go back">
          <Icon name="arrow-left" size={22} color={colors.onSurface} />
        </Pressable>
        <AppText size={17} weight="semibold" color={colors.onSurface} style={{ flex: 1 }} numberOfLines={1}>
          {entry?.headword || 'Word Detail'}
        </AppText>
        {entry ? (
          <Pressable
            onPress={async () => {
              await api(`/library/words/${entry.id}`, { method: 'PATCH', body: { is_favourite: !entry.is_favourite } });
              invalidate();
            }}
            accessibilityLabel="Toggle favourite"
          >
            <Icon name={entry.is_favourite ? 'star' : 'star-outline'} size={22} color={entry.is_favourite ? colors.accent : colors.muted} />
          </Pressable>
        ) : null}
      </View>

      <ScrollView contentContainerStyle={styles.body}>
        {q.isLoading ? (
          <Skeleton height={180} rounded={16} />
        ) : q.isError || !entry ? (
          <EmptyState icon="alert-circle-outline" title="Word not found" description="It may have been removed." />
        ) : (
          <View style={{ gap: 14 }}>
            {/* Canonical Word DNA (read-only) */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.accent}>
                {entry.canonical ? 'Canonical Word DNA (Read-Only)' : 'Private Personal Word'}
              </AppText>
              <AppText size={22} weight="semibold" color={colors.brand}>{entry.headword}</AppText>
              <AppText size={12} color={colors.muted}>
                Status (FSRS-6): {learningStatusLabel(entry.learning_status)}
                {entry.canonical?.part_of_speech ? ` · ${entry.canonical.part_of_speech}` : ''}
                {entry.canonical?.cefr ? ` · ${entry.canonical.cefr}` : ''}
                {entry.canonical?.ipa ? ` · ${entry.canonical.ipa}` : ''}
              </AppText>
              {entry.canonical?.simple_definition ? (
                <AppText size={14} color={colors.onSurface} style={{ marginTop: 4 }}>
                  {entry.canonical.simple_definition}
                </AppText>
              ) : (
                <AppText size={13} color={colors.muted}>
                  No verified canonical Word DNA record linked. Add your own meaning below.
                </AppText>
              )}
              {entry.canonical?.synonyms?.length ? (
                <AppText size={12} color={colors.muted}>
                  Synonyms: {entry.canonical.synonyms.slice(0, 6).join(', ')}
                </AppText>
              ) : null}
              <View style={{ flexDirection: 'row', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
                <Button
                  label="Ask Raman"
                  icon="chat-processing-outline"
                  size="md"
                  onPress={() =>
                    router.push(
                      `/raman?word=${encodeURIComponent(entry.headword)}&entry_id=${entry.id}${entry.word_id ? `&word_id=${entry.word_id}` : ''}&mode=learning` as Href,
                    )
                  }
                  testID="personal-word-ask-raman"
                />
                {entry.word_id ? (
                  <Button
                    label="Full Word DNA"
                    variant="secondary"
                    size="md"
                    onPress={() => router.push(`/word/${entry.word_id}` as Href)}
                  />
                ) : null}
              </View>
            </View>

            {/* Personal Notes (isolated from canonical Word DNA) */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Your Personal Notes (Private)</AppText>
              <AppText size={11} color={colors.muted}>
                Stored privately for you. Never overwrites shared editorial Word DNA or FSRS scheduling.
              </AppText>
              <TextInput value={curMeaning} onChangeText={setMeaning} placeholder="Personal meaning" placeholderTextColor={colors.muted} style={styles.input} />
              <TextInput value={curNotes} onChangeText={setNotes} placeholder="Notes & nuances" placeholderTextColor={colors.muted} multiline style={[styles.input, { minHeight: 72 }]} />
              <TextInput value={curExample} onChangeText={setExample} placeholder="Your example sentence" placeholderTextColor={colors.muted} style={styles.input} />
              <TextInput value={curMnemonic} onChangeText={setMnemonic} placeholder="Memory association / mnemonic" placeholderTextColor={colors.muted} style={styles.input} />
              <Button label="Save personal notes" size="md" onPress={saveNotes} testID="personal-word-save-notes" />
            </View>

            {/* Tags */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Tags</AppText>
              <View style={styles.chipWrap}>
                {(tagsQ.data?.tags || []).map((t) => {
                  const attached = entry.tags.some((et) => et.id === t.id);
                  return (
                    <Pressable key={t.id} onPress={() => toggleTag(t.id, attached)} style={[styles.chip, attached && styles.chipActive]}>
                      <AppText size={12} color={attached ? colors.surface : colors.onSurface}>#{t.name}</AppText>
                    </Pressable>
                  );
                })}
                {(tagsQ.data?.tags.length || 0) === 0 ? (
                  <AppText size={12} color={colors.muted}>Create tags in My Library → Tags.</AppText>
                ) : null}
              </View>
            </View>

            {/* Collections */}
            <View style={styles.card}>
              <AppText variant="overline" color={colors.muted}>Collections</AppText>
              <View style={styles.chipWrap}>
                {(colsQ.data?.collections || []).map((c) => {
                  const member = entry.collections.some((ec) => ec.id === c.id);
                  return (
                    <Pressable key={c.id} onPress={() => toggleCollection(c.id, member)} style={[styles.chip, member && styles.chipActive]}>
                      <AppText size={12} color={member ? colors.surface : colors.onSurface}>{c.name}</AppText>
                    </Pressable>
                  );
                })}
                {(colsQ.data?.collections.length || 0) === 0 ? (
                  <AppText size={12} color={colors.muted}>Create collections in My Library → Collections.</AppText>
                ) : null}
              </View>
            </View>

            <Button label="Remove from personal library" variant="secondary" size="md" onPress={removeEntry} />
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
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 32,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  card: {
    padding: 14, borderRadius: 14, gap: 8,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  input: {
    borderWidth: 1, borderColor: t.colors.border, borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 10,
    color: t.colors.onSurface, backgroundColor: t.colors.surface, fontSize: 14,
  },
  chipWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
  chipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
}));
