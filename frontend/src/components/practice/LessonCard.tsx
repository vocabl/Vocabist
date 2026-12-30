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
  const { colors } = useTheme();
  return (
    <View style={styles.card} testID="teach-card">
      <View style={styles.pill}>
        <AppText variant="overline" color={colors.onBrandTertiary}>{reinforce ? 'Quick recap' : 'New word'}</AppText>
      </View>
      <AppText weight="bold" family="display" size={38} style={{ marginTop: 10, lineHeight: 44, letterSpacing: -0.6 }} accessibilityRole="header">
        {card.headword}
      </AppText>
      <View style={styles.meta}>
        {ipaLine(card) ? <AppText variant="body" color={colors.onSurfaceTertiary}>{ipaLine(card)}</AppText> : null}
        {card.part_of_speech ? <AppText variant="body" color={colors.muted} style={{ fontStyle: 'italic' }}>{card.part_of_speech}</AppText> : null}
        {card.cefr ? <CefrBadge level={card.cefr} /> : null}
      </View>
      {card.simple_definition ? <AppText size={19} weight="medium" style={{ marginTop: 18, lineHeight: 27 }}>{card.simple_definition}</AppText> : null}
      {card.easy_meaning ? (
        <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 10 }}>
          <AppText variant="body" weight="semibold" color={colors.onSurfaceTertiary}>In simple words: </AppText>
          {card.easy_meaning}
        </AppText>
      ) : null}
      {card.example ? (
        <View style={styles.example}>
          <AppText variant="body" style={{ lineHeight: 24 }}>
            {highlightWord(card.example, card.headword).map((s, i) =>
              s.match ? <AppText key={i} variant="body" weight="semibold" color={colors.brand}>{s.text}</AppText> : s.text,
            )}
          </AppText>
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderBottomWidth: 3.5,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    ...t.shadow.sm,
  },
  pill: {
    alignSelf: 'flex-start',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brandTertiary,
  },
  meta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: t.spacing.md, rowGap: 6, marginTop: 6 },
  example: {
    marginTop: 18,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    backgroundColor: t.colors.surfaceTertiary,
    borderLeftWidth: 4,
    borderLeftColor: t.colors.accent,
  },
}));
