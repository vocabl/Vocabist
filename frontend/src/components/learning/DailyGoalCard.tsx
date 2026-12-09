import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Button } from '../Button';
import { ProgressBar } from '../ProgressBar';
import { goalA11yLabel, goalLabel, type GoalSummary } from '@/src/utils/dailyGoal';
import { DayMetrics } from './DayMetrics';

type Action = { label: string; onPress: () => void; testID?: string };

type Props = {
  /** Distinct words practised today (new + reviewed, each once). */
  done: number;
  target: number;
  /** Today's counts from /home/summary: words practised, new words learned, reviews completed. */
  today: GoalSummary['today'];
  /** What is still in today's plan, from the mission; null while unknown. */
  remaining: { reviews: number; newWords: number; minutes: number } | null;
  primaryAction: Action;
  secondaryAction?: Action;
  testID?: string;
  /** Words to go and the time left, or what was done (dailyGoal.goalNote). */
  note?: string | null;
  /** Replaces the "Up next" line built from `remaining`. */
  nextText?: string | null;
  /** Streak status line, e.g. "3 days in a row. Today counts." */
  streakText?: string | null;
  /** Title once the target is reached. */
  completeTitle?: string;
};

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

function remainingLine(r: Props['remaining']): string | null {
  if (!r) return null;
  const parts: string[] = [];
  if (r.reviews > 0) parts.push(plural(r.reviews, 'review'));
  if (r.newWords > 0) parts.push(plural(r.newWords, 'new word'));
  if (!parts.length) return "Nothing left in today's plan.";
  return `Up next: ${parts.join(' and ')}${r.minutes ? ` · about ${r.minutes} min` : ''}`;
}

/**
 * Today's goal in words practised (the same number Practice and Profile show), progress
 * toward it and the main action to keep learning.
 */
export function DailyGoalCard({
  done, target, today, remaining, primaryAction, secondaryAction, testID,
  note, nextText, streakText, completeTitle = "Today's goal is done",
}: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const complete = target > 0 && done >= target;
  const next = nextText !== undefined ? nextText : remainingLine(remaining);
  return (
    <View style={styles.card} testID={testID}>
      <AppText variant="overline" color={colors.brand}>Daily goal · words practised</AppText>
      <View style={styles.titleRow}>
        <AppText variant="title" accessibilityRole="header">
          {complete ? completeTitle : goalLabel({ done, target })}
        </AppText>
      </View>
      <ProgressBar
        value={target ? done / target : 0}
        accessibilityLabel={goalA11yLabel({ done, target })}
        style={{ marginTop: 12 }}
        testID="daily-goal-progress"
      />
      {note ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }} testID="daily-goal-note">{note}</AppText> : null}

      <View style={{ marginTop: 14 }}>
        <DayMetrics today={today} explain />
      </View>

      {next ? <AppText variant="caption" color={colors.onSurfaceTertiary} style={{ marginTop: 16 }} testID="daily-goal-next">{next}</AppText> : null}
      {streakText ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }} testID="daily-goal-streak">{streakText}</AppText>
      ) : null}

      <Button label={primaryAction.label} onPress={primaryAction.onPress} testID={primaryAction.testID} style={{ marginTop: 12 }} />
      {secondaryAction ? (
        <Pressable
          onPress={secondaryAction.onPress}
          testID={secondaryAction.testID}
          accessibilityRole="button"
          style={({ pressed }) => [styles.secondary, pressed && { opacity: 0.6 }]}
        >
          <AppText variant="label" color={colors.brand}>{secondaryAction.label}</AppText>
        </Pressable>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    ...t.shadow.sm,
  },
  titleRow: { flexDirection: 'row', alignItems: 'baseline', gap: t.spacing.sm, marginTop: 6, flexWrap: 'wrap' },
  secondary: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
}));
