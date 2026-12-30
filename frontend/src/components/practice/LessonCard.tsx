import React from 'react';
import { ipaLine } from '@/src/utils/pronunciation';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { CefrBadge } from '../CefrBadge';
import type { QuestionCard } from '@/src/utils/practiceSession';
import { highlightWord } from '@/src/utils/highlight';

type Props = { card: QuestionCard; reinforce?: boolean };

/** Short introduction before a new word is tested (or a recap after repeated misses). */
export function LessonCard({ card, reinforce }: Props) {
  const styles = useStyles();
  const { colors, stage } = useTheme();
  const ipa = ipaLine(card);
  return (
    <View style={[styles.card, { backgroundColor: stage.wordBg }]} testID="teach-card">
      <View style={[styles.pill, { backgroundColor: reinforce ? stage.highlightBg : colors.brandTertiary }]}>
        <AppText variant="overline" color={reinforce ? stage.highlightInk : colors.onBrandTertiary}>
          {reinforce ? 'Quick recap' : 'New word'}
        </AppText>
      </View>
      <AppText
        weight="bold"
        family="display"
        size={40}
        color={stage.wordInk}
        style={{ marginTop: 12, lineHeight: 46, letterSpacing: -0.7 }}
        accessibilityRole="header"
      >
        {card.headword}
      </AppText>
      <View style={styles.meta}>
        {ipa ? <AppText variant="body" color={stage.wordMuted}>{ipa}</AppText> : null}
        {card.part_of_speech ? <AppText variant="body" color={stage.wordMuted} style={{ fontStyle: 'italic' }}>{card.part_of_speech}</AppText> : null}
        {card.cefr ? <CefrBadge level={card.cefr} /> : null}
      </View>
      {card.simple_definition ? (
        <AppText size={19} weight="medium" color={stage.wordInk} style={{ marginTop: 18, lineHeight: 27 }}>
          {card.simple_definition}
        </AppText>
      ) : null}
      {card.easy_meaning ? (
        <AppText variant="body" color={stage.wordMuted} style={{ marginTop: 10 }}>
          <AppText variant="body" weight="semibold" color={stage.wordInk}>In simple words: </AppText>
          {card.easy_meaning}
        </AppText>
      ) : null}
      {card.example ? (
        <View style={[styles.example, { backgroundColor: stage.highlightBg, borderLeftColor: colors.accent }]}>
          <AppText variant="body" color={stage.wordInk} style={{ lineHeight: 24 }}>
            {highlightWord(card.example, card.headword).map((s, i) =>
              s.match ? (
                <AppText key={i} variant="body" weight="bold" color={stage.highlightInk}>
                  {s.text}
                </AppText>
              ) : (
                s.text
              ),
            )}
          </AppText>
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    borderRadius: t.radius.lg,
    padding: t.spacing.xl,
  },
  pill: {
    alignSelf: 'flex-start',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
  },
  meta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: t.spacing.md, rowGap: 6, marginTop: 6 },
  example: {
    marginTop: 18,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
  },
}));
