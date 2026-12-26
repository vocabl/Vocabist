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
  /** Render inside the Midnight Navy editorial hero (Concept A). */
  hero?: boolean;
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
  note, nextText, streakText, completeTitle = "Today's goal is done", hero = false,
}: Props) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const ratio = target > 0 ? Math.max(0, Math.min(1, done / target)) : 0;
  const pct = Math.round(ratio * 100);
  const complete = target > 0 && done >= target;
  const next = nextText !== undefined ? nextText : remainingLine(remaining);

  // In light mode hero, surface is Midnight Navy (#0B2545) with Warm Ivory text.
  // In dark mode hero, surface is elevated Midnight Navy (#15233A) with Warm Ivory text.
  const heroFg = hero ? (scheme === 'dark' ? colors.onSurface : colors.onBrand) : colors.onSurface;
  const heroMuted = hero ? (scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.74)') : colors.muted;
  const heroTrack = hero ? 'rgba(248,244,234,0.16)' : colors.track;
  const ringColor = complete ? colors.success : hero ? colors.accent : colors.brand;

  return (
    <View style={[hero ? styles.heroWrap : styles.card, !hero && complete && styles.cardComplete]} testID={testID}>
      <View style={styles.heroRow}>
        <ProgressRing
          size={80}
          strokeWidth={8}
          progress={ratio}
          color={ringColor}
          track={heroTrack}
          animated
          accessibilityLabel={goalA11yLabel({ done, target })}
          testID="daily-goal-progress"
          centerNode={
            complete ? (
              <Icon name="check-bold" size={26} color={colors.success} />
            ) : (
              <AppText variant="heading" color={heroFg} numberOfLines={1} adjustsFontSizeToFit>
                {pct}%
              </AppText>
            )
          }
        />
        <View style={styles.heroCopy}>
          <AppText
            variant="overline"
            color={complete ? colors.success : colors.accent}
            style={styles.overline}
          >
            Daily goal · words practised
          </AppText>
          <AppText variant="title" color={heroFg} accessibilityRole="header" style={styles.title}>
            {complete ? completeTitle : goalLabel({ done, target })}
          </AppText>
          {note ? (
            <AppText variant="caption" color={heroMuted} style={styles.note} testID="daily-goal-note">
              {note}
            </AppText>
          ) : null}
        </View>
      </View>

      {hero ? (
        <View style={styles.heroTray}>
          <DayMetrics today={today} explain />
        </View>
      ) : (
        <View style={styles.metricsTray}>
          <DayMetrics today={today} explain />
        </View>
      )}

      {next ? (
        <View style={styles.infoRow}>
          <Icon name="compass-outline" size={16} color={complete ? colors.success : colors.accent} />
          <AppText variant="caption" color={hero ? heroMuted : colors.onSurfaceTertiary} style={styles.infoText} testID="daily-goal-next">
            {next}
          </AppText>
        </View>
      ) : null}
      {streakText ? (
        <View style={styles.streakRow}>
          <Icon name="fire" size={15} color={colors.accent} />
          <AppText variant="caption" color={heroMuted} style={styles.infoText} testID="daily-goal-streak">
            {streakText}
          </AppText>
        </View>
      ) : null}

      {hero ? (
        <View style={styles.heroCtaRow}>
          <Button
            label={primaryAction.label}
            onPress={primaryAction.onPress}
            variant="accent"
            icon={complete ? 'lightning-bolt' : 'play'}
            testID={primaryAction.testID}
            style={styles.heroPrimaryBtn}
          />
          {secondaryAction ? (
            <Pressable
              onPress={secondaryAction.onPress}
              testID={secondaryAction.testID}
              accessibilityRole="button"
              style={({ pressed }) => [styles.heroSecondary, pressed && { opacity: 0.7 }]}
            >
              <AppText variant="label" color={heroFg} numberOfLines={1}>{secondaryAction.label}</AppText>
            </Pressable>
          ) : null}
        </View>
      ) : (
        <>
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
        </>
      )}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  heroWrap: {
    paddingTop: t.spacing.lg,
    borderTopWidth: 1,
    borderTopColor: 'rgba(248,244,234,0.14)',
  },
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    ...t.shadow.md,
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
    marginTop: 4,
  },
  metricsTray: {
    marginTop: t.spacing.lg,
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.md,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.sm,
  },
  heroTray: {
    marginTop: t.spacing.md,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.xs,
  },
  infoRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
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
  heroCtaRow: {
    marginTop: t.spacing.lg,
    gap: t.spacing.sm,
  },
  heroPrimaryBtn: {
    width: '100%',
  },
  heroSecondary: {
    minHeight: t.layout.minTouch,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: t.radius.md,
    borderWidth: 1,
    borderColor: 'rgba(248,244,234,0.28)',
    paddingHorizontal: t.spacing.md,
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
