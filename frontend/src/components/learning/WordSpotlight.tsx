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
      style={styles.wrap}
    >
      <View style={styles.topRow}>
        <View style={styles.eyebrowRow}>
          <View style={[styles.dot, { backgroundColor: colors.accent }]} />
          <AppText variant="overline" color={colors.accent} style={styles.eyebrow}>
            {word.reason || 'Word spotlight'}
          </AppText>
        </View>
        {word.cefr ? <CefrBadge level={word.cefr} /> : null}
      </View>

      <AppText
        family="display"
        weight="bold"
        size={36}
        style={styles.headword}
        numberOfLines={2}
      >
        {word.headword}
      </AppText>

      {word.phonetic || word.part_of_speech ? (
        <AppText variant="caption" color={colors.muted} style={styles.meta}>
          {[word.phonetic, word.part_of_speech].filter(Boolean).join(' · ')}
        </AppText>
      ) : null}

      <View style={styles.quoteBar}>
        <View style={[styles.quoteStripe, { backgroundColor: stage.heroCtaBg }]} />
        <AppText variant="body" color={colors.onSurface} style={styles.meaning} numberOfLines={3}>
          {word.simple_definition}
        </AppText>
      </View>

      <View style={styles.linkRow}>
        <AppText variant="label" color={colors.brand}>
          Explore word &amp; examples
        </AppText>
        <Icon name="arrow-right" size={16} color={colors.brand} />
      </View>
    </TactilePress>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: {
    paddingVertical: t.spacing.lg,
    borderBottomWidth: 1,
    borderBottomColor: t.colors.divider,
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
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
  },
  eyebrow: {
    letterSpacing: 0.8,
    textTransform: 'uppercase',
  },
  headword: {
    marginTop: 8,
    lineHeight: 42,
    letterSpacing: -0.7,
    color: t.colors.onSurface,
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
    gap: 6,
    marginTop: t.spacing.md,
  },
}));
