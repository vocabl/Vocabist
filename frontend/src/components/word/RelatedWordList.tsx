import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { CefrBadge } from '../CefrBadge';
import { Icon } from '../Icon';

export type WordRef = {
  id: string | null;
  headword: string;
  cefr?: string | null;
  part_of_speech?: string | null;
  simple_definition?: string | null;
};

type Props = {
  /** Small label above the list, e.g. "Similar meaning". */
  label: string;
  items: WordRef[];
  /** Shown before each word for screen readers, e.g. "synonym". */
  kind: string;
  /** Words in the library open their page; others are searched in Discover. */
  onOpen: (item: WordRef) => void;
  /** Show the part of speech next to the word (word family). */
  showPartOfSpeech?: boolean;
  testID?: string;
};

/**
 * A labelled group of related words. Words that are in the library are rows
 * with their meaning (tap opens the word); words that are not yet in the library
 * are a compact line of searchable words, so the group never looks like a wall
 * of "missing" entries.
 */
export function RelatedWordList({ label, items, kind, onOpen, showPartOfSpeech, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  if (!items.length) return null;
  const linked = items.filter((x) => x.id);
  const others = items.filter((x) => !x.id);
  const dotColor =
    kind === 'synonym'
      ? colors.success
      : kind === 'antonym'
        ? colors.error
        : kind === 'often confused with'
          ? colors.warning
          : kind === 'word family'
            ? colors.brand
            : colors.accent;

  return (
    <View style={styles.group} testID={testID}>
      <View style={styles.labelRow}>
        <View style={[styles.dot, { backgroundColor: dotColor }]} />
        <AppText variant="overline" color={colors.onSurfaceTertiary}>{label}</AppText>
        <AppText variant="caption" color={colors.muted}>{`· ${items.length}`}</AppText>
      </View>
      {linked.length ? (
        <View style={styles.surface}>
          {linked.map((it, i) => (
            <Pressable
              key={`${it.headword}-${i}`}
              onPress={() => onOpen(it)}
              testID={`related-chip-${it.headword}`}
              accessibilityRole="button"
              accessibilityLabel={`${kind} ${it.headword}${it.part_of_speech && showPartOfSpeech ? `, ${it.part_of_speech}` : ''}`}
              accessibilityHint="Opens this word"
              style={({ pressed }) => [styles.row, i > 0 && styles.divider, pressed && styles.pressed]}
            >
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={styles.head}>
                  <AppText variant="bodyStrong">{it.headword}</AppText>
                  {showPartOfSpeech && it.part_of_speech ? (
                    <AppText variant="caption" color={colors.muted} style={{ fontStyle: 'italic' }}>{it.part_of_speech}</AppText>
                  ) : null}
                  {it.cefr ? <CefrBadge level={it.cefr} small /> : null}
                </View>
                {it.simple_definition ? (
                  <AppText variant="caption" color={colors.muted} numberOfLines={1} style={{ marginTop: 2 }}>{it.simple_definition}</AppText>
                ) : null}
              </View>
              <Icon name="chevron-right" size={20} color={colors.muted} />
            </Pressable>
          ))}
        </View>
      ) : null}
      {others.length ? (
        <View style={[styles.inline, linked.length ? { marginTop: 8 } : null]}>
          {others.map((it, i) => (
            <Pressable
              key={`${it.headword}-o${i}`}
              onPress={() => onOpen(it)}
              testID={`related-chip-${it.headword}`}
              accessibilityRole="button"
              accessibilityLabel={`${kind} ${it.headword}`}
              accessibilityHint="Searches for this word in Discover"
              hitSlop={{ top: 4, bottom: 4 }}
              style={({ pressed }) => [styles.word, pressed && styles.pressed]}
            >
              <AppText variant="body" weight="medium">{it.headword}</AppText>
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  group: { marginBottom: t.spacing.lg },
  labelRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 8 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  surface: {
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg,
    overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 56, paddingVertical: 10 },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, flexWrap: 'wrap' },
  inline: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  word: {
    minHeight: 38, justifyContent: 'center', paddingHorizontal: t.spacing.md, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary, borderWidth: 1, borderColor: t.colors.divider,
  },
  pressed: { opacity: 0.8 },
}));
