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
 * Calm, honest open editorial steps shown on a brand-new learner's dashboard before
 * any reviews or personalised recommendations exist. Contains no invented words
 * or fake progress.
 */
export function FirstSessionGuide({ testID = 'first-session-guide' }: { testID?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();

  return (
    <View style={styles.list} testID={testID}>
      {STEPS.map((step, i) => (
        <View
          key={step.title}
          style={[styles.row, i < STEPS.length - 1 && styles.rowDivider]}
        >
          <IconTile name={step.icon} tone={step.tone} size={42} />
          <View style={styles.copy}>
            <View style={styles.headRow}>
              <View style={styles.stepNum}>
                <AppText variant="overline" color={colors.brand}>0{i + 1}</AppText>
              </View>
              <AppText variant="bodyStrong" style={{ flex: 1 }}>{step.title}</AppText>
            </View>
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
  list: {
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.xs,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.md,
    paddingVertical: t.spacing.lg,
  },
  rowDivider: {
    borderBottomWidth: 1,
    borderBottomColor: t.colors.divider,
  },
  headRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.xs,
  },
  stepNum: {
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: t.radius.sm,
    backgroundColor: t.colors.brandTertiary,
  },
  copy: { flex: 1, minWidth: 0 },
  desc: { marginTop: 4, lineHeight: 19 },
}));
