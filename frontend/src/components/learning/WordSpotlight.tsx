import React from 'react';
import { View } from 'react-native';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { CefrBadge } from '../CefrBadge';
import { Icon } from '../Icon';
import { TactilePress } from '../Motion';

export type SpotlightWord = {
  id: string;
  headword: string;
  simple_definition: string;
  cefr?: string | null;
  part_of_speech?: string | null;
  phonetic?: string | null;
  reason?: string | null;
};

/**
 * Unboxed, typography-led Word Spotlight section placed directly on Home's open canvas.
 * Renders only real fetched vocabulary — never fabricates content or metrics.
 */
export function WordSpotlight({
  word,
  onPress,
  testID = 'home-word-spotlight',
}: {
  word: SpotlightWord;
  onPress: () => void;
  testID?: string;
}) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stage = stageTones[scheme];

  return (
    <TactilePress
      onPress={onPress}
      haptic
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={`Word spotlight: ${word.headword}. ${word.simple_definition}`}
      style={[styles.wrap, { backgroundColor: stage.wordBg }]}
    >
      <View style={styles.topRow}>
        <View style={styles.eyebrowRow}>
          <View style={[styles.dot, { backgroundColor: colors.accent }]} />
          <AppText variant="overline" color={colors.accent} style={styles.eyebrow} numberOfLines={1}>
            {word.reason || 'Featured word'}
          </AppText>
        </View>
        {word.cefr ? <CefrBadge level={word.cefr} /> : null}
      </View>

      <AppText
        family="display"
        weight="bold"
        size={38}
        color={stage.wordInk}
        style={styles.headword}
        numberOfLines={2}
      >
        {word.headword}
      </AppText>

      {word.phonetic || word.part_of_speech ? (
        <AppText variant="caption" color={stage.wordMuted} style={styles.meta}>
          {[word.phonetic, word.part_of_speech].filter(Boolean).join(' · ')}
        </AppText>
      ) : null}

      <View style={styles.quoteBar}>
        <View style={[styles.quoteStripe, { backgroundColor: stage.heroCtaBg }]} />
        <AppText variant="body" color={stage.wordInk} style={styles.meaning} numberOfLines={3}>
          {word.simple_definition}
        </AppText>
      </View>

      <View style={styles.linkRow}>
        <View style={[styles.ctaPill, { backgroundColor: stage.highlightBg }]}>
          <AppText variant="caption" weight="semibold" color={stage.highlightInk}>
            Discover meaning &amp; examples
          </AppText>
          <Icon name="arrow-right" size={15} color={stage.highlightInk} />
        </View>
      </View>
    </TactilePress>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: {
    marginTop: t.spacing.xl,
    padding: t.spacing.xl,
    borderRadius: t.radius.lg,
  },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: t.spacing.sm,
  },
  eyebrowRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    flex: 1,
    minWidth: 0,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
  },
  eyebrow: {
    letterSpacing: 0.8,
    textTransform: 'uppercase',
    flexShrink: 1,
  },
  headword: {
    marginTop: 10,
    lineHeight: 44,
    letterSpacing: -0.8,
  },
  meta: {
    marginTop: 2,
    fontStyle: 'italic',
  },
  quoteBar: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: t.spacing.md,
    marginTop: t.spacing.md,
  },
  quoteStripe: {
    width: 3.5,
    borderRadius: 2,
  },
  meaning: {
    flex: 1,
    lineHeight: 22,
  },
  linkRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: t.spacing.lg,
  },
  ctaPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: t.radius.pill,
  },
}));
