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
      style={[styles.wrap, { backgroundColor: stage.wordBg, borderColor: stage.wordBorder }]}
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
        size={34}
        color={stage.wordInk}
        style={styles.headword}
        numberOfLines={2}
      >
        {word.headword}
      </AppText>

      {word.phonetic || word.part_of_speech ? (
        <View style={styles.metaRow}>
          {word.phonetic ? (
            <View style={[styles.ipaPill, { backgroundColor: colors.surface, borderColor: stage.wordBorder }]}>
              <AppText variant="caption" weight="medium" color={stage.wordInk}>
                {word.phonetic}
              </AppText>
            </View>
          ) : null}
          {word.part_of_speech ? (
            <AppText variant="caption" color={stage.wordMuted} style={styles.pos}>
              {word.part_of_speech}
            </AppText>
          ) : null}
        </View>
      ) : null}

      <View style={styles.quoteBar}>
        <View style={[styles.quoteStripe, { backgroundColor: stage.heroCtaBg }]} />
        <AppText variant="body" color={stage.wordInk} style={styles.meaning} numberOfLines={2}>
          {word.simple_definition}
        </AppText>
      </View>

      <View style={styles.linkRow}>
        <View style={[styles.ctaPill, { backgroundColor: stage.highlightBg }]}>
          <AppText variant="caption" weight="semibold" color={stage.highlightInk}>
            Explore word &amp; examples
          </AppText>
          <Icon name="arrow-right" size={14} color={stage.highlightInk} />
        </View>
      </View>
    </TactilePress>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: {
    padding: t.spacing.lg,
    borderRadius: t.radius.lg,
    borderWidth: 1,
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
    marginTop: 6,
    lineHeight: 40,
    letterSpacing: -0.7,
  },
  metaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
    marginTop: 4,
  },
  ipaPill: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: t.radius.pill,
    borderWidth: 1,
  },
  pos: {
    fontStyle: 'italic',
  },
  quoteBar: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: t.spacing.sm + 2,
    marginTop: t.spacing.sm + 2,
  },
  quoteStripe: {
    width: 3.5,
    borderRadius: 2,
  },
  meaning: {
    flex: 1,
    lineHeight: 21,
  },
  linkRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: t.spacing.md,
  },
  ctaPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 11,
    paddingVertical: 6,
    borderRadius: t.radius.pill,
  },
}));
