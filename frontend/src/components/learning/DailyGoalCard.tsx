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
      <View
        style={[
          styles.accentStripe,
          { backgroundColor: complete ? colors.success : firstSession ? colors.accent : colors.brand },
        ]}
      />
      <View style={styles.heroRow}>
        <View style={styles.heroCopy}>
          <View
            style={[
              styles.eyebrowPill,
              {
                backgroundColor: complete
                  ? colors.successSoft
                  : firstSession
                    ? colors.warningSoft
                    : colors.brandTertiary,
              },
            ]}
          >
            <AppText
              variant="overline"
              numberOfLines={1}
              color={
                complete
                  ? colors.success
                  : firstSession
                    ? colors.onWarningSoft
                    : colors.onBrandTertiary
              }
              style={styles.overline}
            >
              {firstSession ? 'First session · Ready' : 'Daily goal'}
            </AppText>
          </View>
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
          size={84}
          strokeWidth={firstSession ? 7 : 9}
          progress={ratio}
          color={complete ? colors.success : colors.brand}
          track={colors.track}
          animated
          accessibilityLabel={goalA11yLabel({ done, target })}
          testID="daily-goal-progress"
          centerNode={
            complete ? (
              <Icon name="check-bold" size={28} color={colors.success} />
            ) : firstSession ? (
              <Icon name="book-open-page-variant-outline" size={28} color={colors.brand} />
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
              <AppText variant="caption" weight="semibold" color={colors.onBrandTertiary}>{tag}</AppText>
            </View>
          ))}
        </View>
      ) : null}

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
          style={({ pressed }) => [styles.secondary, pressed && { opacity: 0.65 }]}
        >
          <AppText variant="label" color={colors.brand}>{secondaryAction.label}</AppText>
        </Pressable>
      ) : null}

      <View style={styles.metricsTray}>
        {firstSession ? (
          <AppText variant="overline" color={colors.muted} style={styles.trayLabel}>
            Starts filling as you practise
          </AppText>
        ) : null}
        <DayMetrics today={today} explain />
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderBottomWidth: 3.5,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    paddingTop: t.spacing.xl + 2,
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
    height: 5,
    backgroundColor: t.colors.brand,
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
  eyebrowPill: {
    alignSelf: 'flex-start',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
  },
  overline: {
    letterSpacing: 0.5,
    textTransform: 'uppercase',
  },
  title: {
    marginTop: 8,
  },
  note: {
    marginTop: 5,
  },
  tagsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: t.spacing.md,
  },
  tag: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brandTertiary,
  },
  metricsTray: {
    marginTop: t.spacing.lg,
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.md,
    borderWidth: 1,
    borderColor: t.colors.border,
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
