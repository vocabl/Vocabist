import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { IconTile, type Tone } from '../ListRow';
import type { Icon } from '../Icon';

type IconName = React.ComponentProps<typeof Icon>['name'];

const STEPS: { icon: IconName; tone: Tone; title: string; description: string }[] = [
  {
    icon: 'book-open-page-variant-outline',
    tone: 'brand',
    title: 'Learn words in context',
    description: 'Clear meanings and practical examples matched to your level and English variety.',
  },
  {
    icon: 'history',
    tone: 'accent',
    title: 'Review at the right moment',
    description: 'Spaced repetition brings each word back right before you would forget it.',
  },
  {
    icon: 'chart-line',
    tone: 'success',
    title: 'Build steady recall',
    description: 'Every practised word fills your daily goal and weekly activity automatically.',
  },
];

/**
 * Calm, honest orientation card shown on a brand-new learner's dashboard before
 * any reviews or personalised recommendations exist. Contains no invented words
 * or fake progress.
 */
export function FirstSessionGuide({ testID = 'first-session-guide' }: { testID?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();

  return (
    <View style={styles.card} testID={testID}>
      {STEPS.map((step, i) => (
        <View key={step.title} style={[styles.row, i > 0 && styles.divider]}>
          <IconTile name={step.icon} tone={step.tone} size={40} />
          <View style={styles.copy}>
            <AppText variant="bodyStrong">{step.title}</AppText>
            <AppText variant="caption" color={colors.muted} style={styles.desc}>
              {step.description}
            </AppText>
          </View>
        </View>
      ))}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.sm,
    ...t.shadow.sm,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    paddingVertical: t.spacing.md,
  },
  divider: {
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
  },
  copy: { flex: 1, minWidth: 0 },
  desc: { marginTop: 2, lineHeight: 18 },
}));
