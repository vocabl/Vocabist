import React from 'react';
import { View } from 'react-native';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { CefrBadge } from '../CefrBadge';
import { Icon } from '../Icon';
import { TactilePress } from '../Motion';

export type FeaturedReadingCardProps = {
  id: string;
  title: string;
  level: string;
  minutes: number;
  topicLabel?: string | null;
  excerpt?: string | null;
  /** Short editorial context or recommendation reason (e.g. "Builds words from your plan"). */
  reason?: string | null;
  /** 0..1 saved reading progress on this device; null/undefined when unopened. */
  progress?: number | null;
  completed?: boolean;
  eyebrow?: string;
  onPress: () => void;
  testID?: string;
  /** Larger showcase treatment when rendered as the primary editorial feature. */
  featured?: boolean;
};

/**
 * Editorial reading card built in the approved Playful Intelligence palette.
 * Avoids awkward truncation and gives titles, CEFR level, reading time, and
 * reading progress clear hierarchy on both Home and Read & Learn.
 */
export function FeaturedReadingCard({
  title,
  level,
  minutes,
  topicLabel,
  excerpt,
  reason,
  progress,
  completed = false,
  eyebrow = 'Featured read',
  onPress,
  testID,
  featured = false,
}: FeaturedReadingCardProps) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stage = stageTones[scheme];
  const pct = typeof progress === 'number' && progress > 0 ? Math.max(0, Math.min(1, progress)) : 0;
  const pctLabel = completed ? 'Finished' : pct > 0 ? `${Math.round(pct * 100)}% read` : null;

  return (
    <TactilePress
      onPress={onPress}
      haptic
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={`${eyebrow}: ${title}. Level ${level}, ${minutes} minute read${pctLabel ? `, ${pctLabel}` : ''}`}
      style={[
        styles.card,
        featured ? styles.cardFeatured : styles.cardStandard,
        {
          backgroundColor: featured ? stage.wordBg : colors.surface,
          borderColor: featured ? stage.wordBorder : colors.border,
        },
      ]}
    >
      <View style={[styles.accentRail, { backgroundColor: completed ? colors.success : colors.accent }]} />
      <View style={styles.content}>
        <View style={styles.topMeta}>
          <View style={styles.eyebrowGroup}>
            <Icon name="book-open-page-variant-outline" size={14} color={completed ? colors.success : colors.accent} />
            <AppText
              variant="overline"
              color={completed ? colors.success : colors.accent}
              style={styles.eyebrow}
              numberOfLines={1}
            >
              {completed ? 'Completed read' : eyebrow}
            </AppText>
          </View>
          <View style={styles.badgeGroup}>
            <CefrBadge level={level} small />
            <View style={[styles.timePill, { backgroundColor: featured ? colors.surface : colors.surfaceTertiary }]}>
              <Icon name="clock-outline" size={12} color={colors.muted} />
              <AppText variant="caption" color={colors.muted} numberOfLines={1}>
                {`${minutes} min`}
              </AppText>
            </View>
          </View>
        </View>

        <AppText
          family="display"
          weight="bold"
          size={featured ? 22 : 19}
          color={featured ? stage.wordInk : colors.onSurface}
          style={styles.title}
        >
          {title}
        </AppText>

        {topicLabel ? (
          <AppText variant="caption" weight="semibold" color={colors.brand} style={styles.topic}>
            {topicLabel}
          </AppText>
        ) : null}

        {excerpt ? (
          <AppText
            variant="body"
            color={featured ? stage.wordMuted : colors.onSurfaceTertiary}
            style={styles.excerpt}
            numberOfLines={3}
          >
            {excerpt}
          </AppText>
        ) : reason ? (
          <AppText
            variant="caption"
            color={featured ? stage.wordMuted : colors.onSurfaceTertiary}
            style={styles.reason}
          >
            {reason}
          </AppText>
        ) : null}

        {pct > 0 || completed ? (
          <View style={styles.progressWrap}>
            <View style={[styles.track, { backgroundColor: featured ? stage.wordBorder : colors.divider }]}>
              <View
                style={[
                  styles.fill,
                  {
                    width: `${completed ? 100 : Math.max(4, Math.round(pct * 100))}%`,
                    backgroundColor: completed ? colors.success : colors.brand,
                  },
                ]}
              />
            </View>
            <AppText variant="caption" color={completed ? colors.success : colors.muted}>
              {pctLabel}
            </AppText>
          </View>
        ) : null}

        <View style={styles.footer}>
          <View style={[styles.ctaRow, { backgroundColor: featured ? stage.highlightBg : colors.brandTertiary }]}>
            <AppText variant="caption" weight="semibold" color={featured ? stage.highlightInk : colors.onBrandTertiary}>
              {completed ? 'Read again' : pct > 0 ? 'Continue reading' : 'Read article'}
            </AppText>
            <Icon name="arrow-right" size={14} color={featured ? stage.highlightInk : colors.onBrandTertiary} />
          </View>
          <AppText variant="caption" color={colors.muted} numberOfLines={1} style={styles.tapHint}>
            Tap any word inside
          </AppText>
        </View>
      </View>
    </TactilePress>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    flexDirection: 'row',
    borderRadius: t.radius.lg,
    borderWidth: 1,
    overflow: 'hidden',
  },
  cardFeatured: {
    ...t.shadow.sm,
  },
  cardStandard: {},
  accentRail: {
    width: 5,
  },
  content: {
    flex: 1,
    paddingVertical: t.spacing.lg,
    paddingHorizontal: t.spacing.lg,
    gap: 6,
  },
  topMeta: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
  },
  eyebrowGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    flexShrink: 1,
  },
  eyebrow: {
    textTransform: 'uppercase',
    letterSpacing: 0.7,
  },
  badgeGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  timePill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: t.radius.pill,
  },
  title: {
    lineHeight: 27,
    letterSpacing: -0.35,
    marginTop: 4,
  },
  topic: {
    marginTop: -2,
  },
  excerpt: {
    lineHeight: 21,
    marginTop: 2,
  },
  reason: {
    lineHeight: 19,
    marginTop: 2,
  },
  progressWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    marginTop: 6,
  },
  track: {
    flex: 1,
    height: 5,
    borderRadius: 3,
    overflow: 'hidden',
  },
  fill: {
    height: 5,
    borderRadius: 3,
  },
  footer: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
    marginTop: t.spacing.sm,
  },
  ctaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: t.radius.pill,
  },
  tapHint: {
    flexShrink: 1,
  },
}));
