import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Button } from '../Button';
import { Icon } from '../Icon';
import { ProgressRing } from '../ProgressRing';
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
  /** Thoughtful first-session presentation when the learner has no history yet. */
  isNew?: boolean;
  /** Real saved preference chips shown on the first-session card (e.g. level, variety, daily time). */
  planTags?: string[];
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
  note, nextText, streakText, completeTitle = "Today's goal is done", isNew = false, planTags,
}: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const ratio = target > 0 ? Math.max(0, Math.min(1, done / target)) : 0;
  const pct = Math.round(ratio * 100);
  const complete = target > 0 && done >= target;
  const firstSession = isNew && done === 0 && !complete;
  const next = nextText !== undefined ? nextText : remainingLine(remaining);

  return (
    <View style={[styles.card, firstSession && styles.cardFirst, complete && styles.cardComplete]} testID={testID}>
      {firstSession ? <View style={styles.accentStripe} /> : null}
      <View style={styles.heroRow}>
        <View style={styles.heroCopy}>
          <AppText
            variant="overline"
            color={complete ? colors.success : colors.accent}
            style={styles.overline}
          >
            {firstSession ? 'Your first session · Ready' : 'Daily goal · words practised'}
          </AppText>
          <AppText variant="title" accessibilityRole="header" style={styles.title}>
            {complete ? completeTitle : goalLabel({ done, target })}
          </AppText>
          {note ? (
            <AppText variant="caption" color={colors.muted} style={styles.note} testID="daily-goal-note">
              {note}
            </AppText>
          ) : null}
        </View>
        <ProgressRing
          size={78}
          strokeWidth={firstSession ? 6 : 8}
          progress={ratio}
          color={complete ? colors.success : colors.brand}
          track={colors.track}
          animated
          accessibilityLabel={goalA11yLabel({ done, target })}
          testID="daily-goal-progress"
          centerNode={
            complete ? (
              <Icon name="check-bold" size={26} color={colors.success} />
            ) : firstSession ? (
              <Icon name="book-open-page-variant-outline" size={26} color={colors.brand} />
            ) : (
              <AppText variant="heading" color={colors.brand} numberOfLines={1} adjustsFontSizeToFit>
                {pct}%
              </AppText>
            )
          }
        />
      </View>

      {firstSession && planTags && planTags.length > 0 ? (
        <View style={styles.tagsRow} testID="first-session-tags">
          {planTags.map((tag) => (
            <View key={tag} style={styles.tag}>
              <AppText variant="caption" color={colors.onBrandTertiary}>{tag}</AppText>
            </View>
          ))}
        </View>
      ) : null}

      <View style={styles.metricsTray}>
        {firstSession ? (
          <AppText variant="overline" color={colors.muted} style={styles.trayLabel}>
            Starts filling as you practise
          </AppText>
        ) : null}
        <DayMetrics today={today} explain />
      </View>

      {next ? (
        <View style={styles.infoRow}>
          <Icon name="compass-outline" size={16} color={complete ? colors.success : colors.accent} />
          <AppText variant="caption" color={colors.onSurfaceTertiary} style={styles.infoText} testID="daily-goal-next">
            {next}
          </AppText>
        </View>
      ) : null}
      {streakText ? (
        <View style={styles.streakRow}>
          <Icon name="fire" size={15} color={colors.accent} />
          <AppText variant="caption" color={colors.muted} style={styles.infoText} testID="daily-goal-streak">
            {streakText}
          </AppText>
        </View>
      ) : null}

      <Button
        label={primaryAction.label}
        onPress={primaryAction.onPress}
        variant={complete ? 'accent' : 'primary'}
        icon={complete ? 'lightning-bolt' : 'play'}
        testID={primaryAction.testID}
        style={styles.primaryBtn}
      />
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
    overflow: 'hidden',
    ...t.shadow.md,
  },
  cardFirst: {
    borderColor: t.colors.borderStrong,
  },
  accentStripe: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 3,
    backgroundColor: t.colors.accent,
  },
  cardComplete: {
    borderColor: t.colors.success,
  },
  heroRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.lg,
  },
  heroCopy: {
    flex: 1,
    minWidth: 0,
  },
  overline: {
    letterSpacing: 0.4,
    textTransform: 'uppercase',
  },
  title: {
    marginTop: 4,
  },
  note: {
    marginTop: 6,
  },
  tagsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: t.spacing.md,
  },
  tag: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brandTertiary,
  },
  metricsTray: {
    marginTop: t.spacing.lg,
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.md,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.sm,
  },
  trayLabel: {
    textTransform: 'uppercase',
    letterSpacing: 0.5,
    fontSize: 11,
    marginBottom: 4,
  },
  infoRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.lg,
  },
  streakRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: 4,
  },
  infoText: {
    flex: 1,
  },
  primaryBtn: {
    marginTop: t.spacing.md,
  },
  secondary: {
    minHeight: t.layout.minTouch,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 4,
  },
}));
