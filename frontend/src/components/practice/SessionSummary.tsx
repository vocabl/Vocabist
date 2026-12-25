import React from 'react';
import { View, Pressable } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Button } from '../Button';
import { Icon } from '../Icon';
import type { ServerSummary } from '@/src/utils/practiceSession';
import { goalA11yLabel, goalLabel, goalProgress, type GoalSummary } from '@/src/utils/dailyGoal';
import { DayMetrics } from '../learning/DayMetrics';
import { ProgressBar } from '../ProgressBar';
import { ProgressRing } from '../ProgressRing';

export type NextAction = { label: string; onPress: () => void; testID: string };

type Props = {
  title: string;
  summary: ServerSummary;
  /** Set when the summary was built on the device because the server could not be reached. */
  localOnly?: boolean;
  actions: NextAction[];
  onDone: () => void;
  onOpenWord: (id: string) => void;
  /** Optional block under the numbers (e.g. today's plan progress). */
  extra?: React.ReactNode;
  /** Today's totals after this session (GET /home/summary; the same numbers as Home), if loaded. */
  today?: GoalSummary | null;
};

/** End-of-session summary built from recorded answers only. */
export function SessionSummary({ title, summary: s, localOnly, actions, onDone, onOpenWord, extra, today }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const needs = s.words.filter((w) => w.needs_review);
  const improved = s.words.filter((w) => w.improved && !w.needs_review);
  const accuracyRatio = s.accuracy == null ? 0 : Math.max(0, Math.min(1, s.accuracy / 100));
  const todayGoal = today ? goalProgress(today) : null;

  return (
    <Animated.View entering={reducedMotion ? undefined : FadeInDown.duration(260)} testID="session-summary">
      <View style={styles.heroCard}>
        <View style={styles.heroTop}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <AppText variant="overline" color={colors.accent}>Session complete</AppText>
            <AppText variant="display" accessibilityRole="header" style={{ marginTop: 4 }}>{title}</AppText>
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>
              {s.words_practised} {s.words_practised === 1 ? 'word' : 'words'} in this session
            </AppText>
          </View>
          <ProgressRing
            size={76}
            strokeWidth={7}
            progress={accuracyRatio}
            color={s.accuracy != null && s.accuracy >= 80 ? colors.success : colors.brand}
            animated
            centerLabel={s.accuracy == null ? '–' : `${s.accuracy}%`}
            accessibilityLabel={`Accuracy ${s.accuracy == null ? 'unavailable' : `${s.accuracy}%`}`}
          />
        </View>

        <View style={styles.stats}>
          <Stat value={String(s.answered)} label={s.answered === 1 ? 'answer' : 'answers'} />
          <View style={styles.divider} />
          <Stat value={String(s.correct)} label="correct" />
          <View style={styles.divider} />
          <Stat value={s.accuracy == null ? '–' : `${s.accuracy}%`} label="accuracy" />
        </View>

        {s.newly_mastered.length ? (
          <View style={styles.masteredBanner}>
            <Icon name="star-four-points" size={16} color={colors.accent} />
            <AppText variant="label" color={colors.onWarningSoft} style={{ flex: 1 }}>
              {s.newly_mastered.length} {s.newly_mastered.length === 1 ? 'word' : 'words'} newly mastered
            </AppText>
          </View>
        ) : null}

        {localOnly ? (
          <AppText variant="caption" color={colors.onWarningSoft} style={{ marginTop: 10 }}>
            Your answers are saved. The summary could not be loaded from the server, so it shows what this device recorded.
          </AppText>
        ) : null}
      </View>

      {today && todayGoal ? (
        <View style={styles.today} testID="session-today">
          <AppText variant="overline" color={todayGoal.complete ? colors.success : colors.brand}>Today so far</AppText>
          <AppText variant="bodyStrong" style={{ marginTop: 4 }}>
            {todayGoal.complete ? "Today's goal is done" : goalLabel(goalProgress(today))}
          </AppText>
          <ProgressBar
            value={todayGoal.fraction}
            color={todayGoal.complete ? colors.success : colors.brand}
            style={{ marginTop: 10, marginBottom: 10 }}
            accessibilityLabel={goalA11yLabel(goalProgress(today))}
          />
          <DayMetrics today={today.today} testID="session-day-metrics" />
        </View>
      ) : null}

      {needs.length ? (
        <WordGroup title="Needs more practice" icon="refresh" tone={colors.warning} words={needs} onOpenWord={onOpenWord} />
      ) : null}
      {improved.length ? (
        <WordGroup title="Getting stronger" icon="trending-up" tone={colors.success} words={improved} onOpenWord={onOpenWord} />
      ) : null}

      {extra}
      <View style={{ gap: 10, marginTop: 28 }}>
        {actions.map((a, i) => (
          <Button
            key={a.testID}
            label={a.label}
            onPress={a.onPress}
            testID={a.testID}
            variant={i === 0 ? (todayGoal?.complete ? 'accent' : 'primary') : 'secondary'}
          />
        ))}
        <Button label="Done" variant="ghost" onPress={onDone} testID="session-done-button" />
      </View>
    </Animated.View>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <AppText variant="title">{value}</AppText>
      <AppText variant="caption" color={colors.muted}>{label}</AppText>
    </View>
  );
}

function WordGroup({ title, icon, tone, words, onOpenWord }: {
  title: string; icon: React.ComponentProps<typeof Icon>['name']; tone: string;
  words: ServerSummary['words']; onOpenWord: (id: string) => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={{ marginTop: 24 }}>
      <View style={styles.groupHead}>
        <Icon name={icon} size={18} color={tone} />
        <AppText variant="label">{title}</AppText>
      </View>
      <View style={styles.list}>
        {words.map((w, i) => (
          <Pressable
            key={w.word_id}
            onPress={() => onOpenWord(w.word_id)}
            accessibilityRole="button"
            accessibilityLabel={`Open ${w.headword}`}
            style={({ pressed }) => [styles.row, i > 0 && styles.rowDivider, pressed && { backgroundColor: colors.surfaceTertiary }]}
          >
            <View style={{ flex: 1 }}>
              <AppText variant="bodyStrong">{w.headword}</AppText>
              {w.simple_definition ? <AppText variant="caption" color={colors.muted} numberOfLines={1}>{w.simple_definition}</AppText> : null}
            </View>
            <Icon name="chevron-right" size={20} color={colors.muted} />
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  heroCard: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.xl,
    ...t.shadow.md,
  },
  heroTop: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  stats: {
    flexDirection: 'row',
    marginTop: t.spacing.lg,
    paddingTop: t.spacing.lg,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
  },
  masteredBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
    backgroundColor: t.colors.warningSoft,
    borderRadius: t.radius.md,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.sm,
  },
  today: {
    marginTop: t.spacing.xl,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  divider: { width: 1, backgroundColor: t.colors.divider, marginHorizontal: t.spacing.md },
  groupHead: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 8 },
  list: { borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary, overflow: 'hidden', ...t.shadow.sm },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 56, paddingVertical: 8 },
  rowDivider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
