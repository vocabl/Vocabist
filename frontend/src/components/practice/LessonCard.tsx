import React from 'react';
import { ipaLine } from '@/src/utils/pronunciation';
import { View } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { CefrBadge } from '../CefrBadge';
import { Icon } from '../Icon';
import type { QuestionCard } from '@/src/utils/practiceSession';
import { highlightWord } from '@/src/utils/highlight';

type Props = { card: QuestionCard; reinforce?: boolean };

/** Short introduction before a new word is tested (or a recap after repeated misses). */
export function LessonCard({ card, reinforce }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();

  return (
    <Animated.View
      entering={reducedMotion ? undefined : FadeInDown.duration(260)}
      style={[styles.card, !reinforce && styles.cardNew]}
      testID="teach-card"
    >
      <View style={styles.topRow}>
        <View style={[styles.badge, reinforce ? styles.badgeRecap : styles.badgeNew]}>
          <Icon
            name={reinforce ? 'refresh' : 'star-four-points'}
            size={13}
            color={reinforce ? colors.brand : colors.accent}
          />
          <AppText variant="overline" color={reinforce ? colors.brand : colors.onWarningSoft}>
            {reinforce ? 'Quick recap' : 'New word'}
          </AppText>
        </View>
        {card.cefr ? <CefrBadge level={card.cefr} /> : null}
      </View>

      <AppText
        weight="semibold"
        family="serif"
        size={40}
        style={styles.headword}
        accessibilityRole="header"
      >
        {card.headword}
      </AppText>

      {(ipaLine(card) || card.part_of_speech) ? (
        <View style={styles.meta}>
          {ipaLine(card) ? <AppText variant="body" color={colors.onSurfaceTertiary}>{ipaLine(card)}</AppText> : null}
          {card.part_of_speech ? <AppText variant="body" color={colors.muted} style={{ fontStyle: 'italic' }}>{card.part_of_speech}</AppText> : null}
        </View>
      ) : null}

      <View style={styles.divider} />

      {card.simple_definition ? (
        <AppText size={20} style={styles.definition}>{card.simple_definition}</AppText>
      ) : null}
      {card.easy_meaning ? (
        <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 10 }}>
          <AppText variant="body" weight="medium" color={colors.onSurfaceTertiary}>In simple words: </AppText>
          {card.easy_meaning}
        </AppText>
      ) : null}
      {card.example ? (
        <View style={[styles.example, !reinforce && { borderLeftColor: colors.accent }]}>
          <AppText variant="body" style={{ lineHeight: 24 }}>
            {highlightWord(card.example, card.headword).map((s, i) =>
              s.match ? <AppText key={i} variant="body" weight="semibold" color={colors.brand}>{s.text}</AppText> : s.text,
            )}
          </AppText>
        </View>
      ) : null}
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    ...t.shadow.md,
  },
  cardNew: {
    borderTopWidth: 3,
    borderTopColor: t.colors.accent,
  },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: t.spacing.sm,
  },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
  },
  badgeNew: {
    backgroundColor: t.colors.warningSoft,
  },
  badgeRecap: {
    backgroundColor: t.colors.brandTertiary,
  },
  headword: {
    marginTop: 14,
    lineHeight: 46,
  },
  meta: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    columnGap: t.spacing.md,
    rowGap: 6,
    marginTop: 4,
  },
  divider: {
    height: 1,
    backgroundColor: t.colors.divider,
    marginTop: t.spacing.lg,
  },
  definition: {
    marginTop: t.spacing.lg,
    lineHeight: 28,
  },
  example: {
    marginTop: 18,
    paddingLeft: t.spacing.md,
    paddingVertical: 2,
    borderLeftWidth: 3,
    borderLeftColor: t.colors.brand,
  },
}));
