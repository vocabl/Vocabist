import React from 'react';
import { Platform, Pressable, View } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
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

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

/**
 * Playful Intelligence Daily Learning Hero Stage:
 * colour-blocked Lagoon Teal stage with Honey Gold momentum arc, Coral-Tangerine primary CTA,
 * and integrated translucent day breakdown.
 */
export function DailyGoalCard({
  done, target, today, remaining, primaryAction, secondaryAction, testID,
  note, nextText, streakText, completeTitle = "Today's goal is done", isNew = false, planTags,
}: Props) {
  const styles = useStyles();
  const { scheme, colors } = useTheme();
  const stage = stageTones[scheme];
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);
  const ratio = target > 0 ? Math.max(0, Math.min(1, done / target)) : 0;
  const pct = Math.round(ratio * 100);
  const complete = target > 0 && done >= target;
  const firstSession = isNew && done === 0 && !complete;
  const next = nextText !== undefined ? nextText : remainingLine(remaining);

  const ctaAnim = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  const onPrimaryPress = () => {
    if (Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    primaryAction.onPress();
  };

  return (
    <View style={[styles.stage, { backgroundColor: stage.heroBg }]} testID={testID}>
      <View style={styles.heroRow}>
        <View style={styles.heroCopy}>
          <View style={styles.eyebrowPill}>
            <AppText variant="overline" numberOfLines={1} color={stage.heroInk} style={styles.overline}>
              {firstSession ? 'First session · Ready' : complete ? 'Goal complete' : "Today's journey"}
            </AppText>
          </View>
          <AppText variant="title" color={stage.heroInk} accessibilityRole="header" style={styles.title}>
            {complete ? completeTitle : goalLabel({ done, target })}
          </AppText>
          {note ? (
            <AppText variant="caption" color={stage.heroMuted} style={styles.note} testID="daily-goal-note">
              {note}
            </AppText>
          ) : null}
        </View>
        <ProgressRing
          size={84}
          strokeWidth={8}
          progress={ratio}
          color={complete ? '#5CE6A0' : stage.heroProgress}
          track={stage.heroTrack}
          animated
          accessibilityLabel={goalA11yLabel({ done, target })}
          testID="daily-goal-progress"
          centerNode={
            complete ? (
              <Icon name="check-bold" size={28} color="#5CE6A0" />
            ) : firstSession ? (
              <Icon name="book-open-page-variant-outline" size={28} color={stage.heroProgress} />
            ) : (
              <AppText variant="heading" color={stage.heroInk} numberOfLines={1} adjustsFontSizeToFit>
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
              <AppText variant="caption" weight="semibold" color={stage.heroInk}>{tag}</AppText>
            </View>
          ))}
        </View>
      ) : null}

      {next ? (
        <View style={styles.infoRow}>
          <Icon name="compass-outline" size={16} color={stage.heroProgress} />
          <AppText variant="caption" color={stage.heroInk} style={styles.infoText} testID="daily-goal-next">
            {next}
          </AppText>
        </View>
      ) : null}
      {streakText ? (
        <View style={styles.streakRow}>
          <Icon name="fire" size={15} color={stage.heroProgress} />
          <AppText variant="caption" color={stage.heroMuted} style={styles.infoText} testID="daily-goal-streak">
            {streakText}
          </AppText>
        </View>
      ) : null}

      <Animated.View style={[styles.ctaWrap, ctaAnim]}>
        <Pressable
          testID={primaryAction.testID}
          onPress={onPrimaryPress}
          onPressIn={() => {
            if (!reducedMotion) scale.set(withSpring(0.975, SPRING_CONFIG));
          }}
          onPressOut={() => {
            if (!reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
          }}
          accessibilityRole="button"
          accessibilityLabel={primaryAction.label}
          style={({ pressed }) => [
            styles.ctaBtn,
            {
              backgroundColor: stage.heroCtaBg,
              borderBottomWidth: pressed ? 1 : 3.5,
              borderBottomColor: stage.heroCtaLip,
            },
            pressed && { transform: [{ translateY: 2 }], opacity: 0.96 },
          ]}
        >
          <Icon name={complete ? 'lightning-bolt' : 'play'} size={20} color={stage.heroCtaInk} />
          <AppText weight="semibold" size={16} color={stage.heroCtaInk}>
            {primaryAction.label}
          </AppText>
        </Pressable>
      </Animated.View>

      {secondaryAction ? (
        <Pressable
          onPress={secondaryAction.onPress}
          testID={secondaryAction.testID}
          accessibilityRole="button"
          style={({ pressed }) => [styles.secondary, pressed && { opacity: 0.7 }]}
        >
          <AppText variant="label" color={stage.heroInk}>{secondaryAction.label}</AppText>
        </Pressable>
      ) : null}

      <View style={[styles.metricsTray, { backgroundColor: colors.surface }]}>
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
  stage: {
    borderRadius: t.radius.lg,
    padding: t.spacing.xl,
    overflow: 'hidden',
    ...t.shadow.md,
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
    backgroundColor: 'rgba(255,255,255,0.16)',
  },
  overline: {
    letterSpacing: 0.6,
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
    backgroundColor: 'rgba(255,255,255,0.14)',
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
  ctaWrap: {
    marginTop: t.spacing.lg,
  },
  ctaBtn: {
    minHeight: 54,
    borderRadius: t.radius.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: t.spacing.sm,
    paddingHorizontal: t.spacing.xl,
  },
  secondary: {
    minHeight: t.layout.minTouch,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 4,
  },
  metricsTray: {
    marginTop: t.spacing.md,
    backgroundColor: 'rgba(0,0,0,0.16)',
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
}));
