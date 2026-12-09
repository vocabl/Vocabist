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
    <View testID="teach-card">
      <AppText variant="overline" color={colors.brand}>{reinforce ? 'Quick recap' : 'New word'}</AppText>
      <AppText weight="semibold" family="serif" size={42} style={{ marginTop: 6, lineHeight: 48 }} accessibilityRole="header">{card.headword}</AppText>
      <View style={styles.meta}>
        {ipaLine(card) ? <AppText variant="body" color={colors.onSurfaceTertiary}>{ipaLine(card)}</AppText> : null}
        {card.part_of_speech ? <AppText variant="body" color={colors.muted} style={{ fontStyle: 'italic' }}>{card.part_of_speech}</AppText> : null}
        {card.cefr ? <CefrBadge level={card.cefr} /> : null}
      </View>
      {card.simple_definition ? <AppText size={20} style={{ marginTop: 20, lineHeight: 28 }}>{card.simple_definition}</AppText> : null}
      {card.easy_meaning ? (
        <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 8 }}>
          <AppText variant="body" weight="medium" color={colors.onSurfaceTertiary}>In simple words: </AppText>
          {card.easy_meaning}
        </AppText>
      ) : null}
      {card.example ? (
        <View style={styles.example}>
          <AppText variant="body" style={{ lineHeight: 24 }}>
            {highlightWord(card.example, card.headword).map((s, i) =>
              s.match ? <AppText key={i} variant="body" weight="semibold" color={colors.onBrandTertiary}>{s.text}</AppText> : s.text,
            )}
          </AppText>
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  meta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: t.spacing.md, rowGap: 6, marginTop: 4 },
  example: { marginTop: 20, paddingLeft: t.spacing.md, borderLeftWidth: 3, borderLeftColor: t.colors.brandTertiary },
}));
