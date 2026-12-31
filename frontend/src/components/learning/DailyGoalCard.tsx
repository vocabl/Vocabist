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
  const complete = target > 0 && done >= target;
  const firstSession = isNew && done === 0 && !complete;
  const next = nextText !== undefined ? nextText : remainingLine(remaining);

  const halfTarget = target > 0 ? Math.max(1, Math.ceil(target / 2)) : 1;
  const milestones = [
    { key: 'start', label: 'Started', reached: done >= 1 },
    { key: 'half', label: 'Halfway', reached: target > 0 && done >= halfTarget },
    { key: 'goal', label: 'Goal met', reached: complete },
  ];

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
          <View style={styles.eyebrowRow}>
            <View style={styles.eyebrowPill}>
              <AppText variant="overline" numberOfLines={1} color={stage.heroInk} style={styles.overline}>
                {firstSession ? 'First session · Ready' : complete ? 'Goal complete' : "Today's journey"}
              </AppText>
            </View>
            {streakText ? (
              <View style={styles.streakInline}>
                <Icon name="fire" size={13} color={stage.heroProgress} />
                <AppText variant="caption" color={stage.heroMuted} numberOfLines={1} testID="daily-goal-streak" style={{ flexShrink: 1 }}>
                  {streakText}
                </AppText>
              </View>
            ) : null}
          </View>
          <AppText variant="title" size={21} color={stage.heroInk} accessibilityRole="header" style={styles.title}>
            {complete ? completeTitle : goalLabel({ done, target })}
          </AppText>
          {note ? (
            <AppText variant="caption" color={stage.heroMuted} style={styles.note} testID="daily-goal-note">
              {note}
            </AppText>
          ) : null}
        </View>
        <ProgressRing
          size={68}
          strokeWidth={7}
          progress={ratio}
          color={complete ? '#5CE6A0' : stage.heroProgress}
          track={stage.heroTrack}
          animated
          accessibilityLabel={goalA11yLabel({ done, target })}
          testID="daily-goal-progress"
          centerNode={
            complete ? (
              <View style={styles.ringCenter}>
                <Icon name="check-bold" size={22} color="#5CE6A0" />
              </View>
            ) : firstSession ? (
              <Icon name="book-open-page-variant-outline" size={24} color={stage.heroProgress} />
            ) : (
              <View style={styles.ringCenter}>
                <AppText family="display" weight="bold" size={19} color={stage.heroInk} style={{ lineHeight: 21 }} numberOfLines={1}>
                  {done}
                </AppText>
                <AppText variant="caption" color={stage.heroMuted} style={{ fontSize: 10, lineHeight: 12 }} numberOfLines={1}>
                  {`of ${target}`}
                </AppText>
              </View>
            )
          }
        />
      </View>

      {/* Compact Daily Journey Milestone Stepper derived from real server goal progress */}
      {!firstSession && target > 0 ? (
        <Pressable
          onPress={secondaryAction?.onPress ?? onPrimaryPress}
          accessibilityRole="button"
          accessibilityLabel={secondaryAction?.label ?? 'View daily progress'}
          style={({ pressed }) => [styles.journeyRow, pressed && { opacity: 0.82 }]}
          testID="daily-goal-journey"
        >
          {milestones.map((ms, idx) => (
            <React.Fragment key={ms.key}>
              {idx > 0 ? (
                <View
                  style={[
                    styles.journeyLine,
                    { backgroundColor: ms.reached ? stage.heroProgress : stage.heroTrack },
                  ]}
                />
              ) : null}
              <View style={styles.journeyStep}>
                <View
                  style={[
                    styles.journeyDot,
                    {
                      backgroundColor: ms.reached ? stage.heroProgress : stage.heroTrack,
                      borderColor: ms.reached ? stage.heroProgress : 'rgba(255,255,255,0.22)',
                    },
                  ]}
                >
                  {ms.reached ? <Icon name="check" size={10} color="#121923" /> : null}
                </View>
                <AppText
                  variant="caption"
                  weight={ms.reached ? 'semibold' : 'regular'}
                  color={ms.reached ? stage.heroInk : stage.heroMuted}
                  style={{ fontSize: 11 }}
                >
                  {ms.label}
                </AppText>
              </View>
            </React.Fragment>
          ))}
        </Pressable>
      ) : null}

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
          <Icon name="compass-outline" size={14} color={stage.heroProgress} />
          <AppText variant="caption" color={stage.heroInk} style={styles.infoText} testID="daily-goal-next" numberOfLines={2}>
            {next}
          </AppText>
        </View>
      ) : null}

      <View style={styles.actionsRow}>
        <Animated.View style={[styles.ctaFlex, ctaAnim]}>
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
                borderBottomWidth: pressed ? 1 : 3,
                borderBottomColor: stage.heroCtaLip,
              },
              pressed && { transform: [{ translateY: 1.5 }], opacity: 0.96 },
            ]}
          >
            <Icon name={complete ? 'lightning-bolt' : 'play'} size={18} color={stage.heroCtaInk} />
            <AppText weight="semibold" size={15} color={stage.heroCtaInk} numberOfLines={1}>
              {primaryAction.label}
            </AppText>
          </Pressable>
        </Animated.View>

        {secondaryAction ? (
          <Pressable
            onPress={secondaryAction.onPress}
            testID={secondaryAction.testID}
            accessibilityRole="button"
            style={({ pressed }) => [styles.secondaryPill, pressed && { opacity: 0.72 }]}
          >
            <AppText variant="caption" weight="semibold" color={stage.heroInk} numberOfLines={1}>
              {secondaryAction.label}
            </AppText>
          </Pressable>
        ) : null}
      </View>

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
    padding: t.spacing.md + 2,
    overflow: 'hidden',
    ...t.shadow.md,
  },
  heroRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
  },
  heroCopy: {
    flex: 1,
    minWidth: 0,
  },
  eyebrowRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
  },
  streakInline: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    flexShrink: 1,
  },
  ringCenter: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  journeyRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: t.spacing.sm + 2,
    paddingVertical: 6,
    paddingHorizontal: t.spacing.sm + 2,
    borderRadius: t.radius.md,
    backgroundColor: 'rgba(255,255,255,0.09)',
  },
  journeyStep: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    flexShrink: 0,
  },
  journeyDot: {
    width: 15,
    height: 15,
    borderRadius: 8,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  journeyLine: {
    flex: 1,
    minWidth: 8,
    height: 2,
    borderRadius: 1,
    marginHorizontal: 4,
  },
  eyebrowPill: {
    alignSelf: 'flex-start',
    paddingHorizontal: 9,
    paddingVertical: 3,
    borderRadius: t.radius.pill,
    backgroundColor: 'rgba(255,255,255,0.16)',
  },
  overline: {
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    fontSize: 10,
  },
  title: {
    marginTop: 6,
    lineHeight: 26,
  },
  note: {
    marginTop: 2,
  },
  tagsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: t.spacing.sm,
  },
  tag: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
    backgroundColor: 'rgba(255,255,255,0.14)',
  },
  infoRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginTop: t.spacing.sm,
  },
  infoText: {
    flex: 1,
  },
  actionsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
  },
  ctaFlex: {
    flex: 1,
    minWidth: 170,
  },
  ctaBtn: {
    minHeight: 46,
    borderRadius: t.radius.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingHorizontal: t.spacing.lg,
  },
  secondaryPill: {
    minHeight: 46,
    paddingHorizontal: t.spacing.md,
    borderRadius: t.radius.md,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.22)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  metricsTray: {
    marginTop: t.spacing.sm + 2,
    borderRadius: t.radius.md,
    paddingHorizontal: t.spacing.md,
    paddingVertical: 6,
  },
  trayLabel: {
    textTransform: 'uppercase',
    letterSpacing: 0.5,
    fontSize: 10,
    marginBottom: 2,
  },
}));
