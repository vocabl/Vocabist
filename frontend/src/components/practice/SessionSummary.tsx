import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Button } from '../Button';
import { Icon } from '../Icon';
import type { ServerSummary } from '@/src/utils/practiceSession';
import { goalA11yLabel, goalLabel, goalProgress, type GoalSummary } from '@/src/utils/dailyGoal';
import { DayMetrics } from '../learning/DayMetrics';
import { ProgressBar } from '../ProgressBar';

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
  const { colors, stage } = useTheme();
  const needs = s.words.filter((w) => w.needs_review);
  const improved = s.words.filter((w) => w.improved && !w.needs_review);
  return (
    <View testID="session-summary">
      <View style={[styles.hero, { backgroundColor: stage.heroBg }]}>
        <AppText variant="overline" color={stage.heroProgress}>Session complete</AppText>
        <AppText variant="display" color={stage.heroInk} accessibilityRole="header" style={{ marginTop: 4 }}>{title}</AppText>
      </View>

      <View style={styles.stats}>
        <Stat value={String(s.answered)} label={s.answered === 1 ? 'answer' : 'answers'} />
        <View style={styles.divider} />
        <Stat value={String(s.correct)} label="correct" />
        <View style={styles.divider} />
        <Stat value={s.accuracy == null ? '–' : `${s.accuracy}%`} label="accuracy" />
      </View>
      <AppText variant="caption" color={colors.muted}>
        {s.words_practised} {s.words_practised === 1 ? 'word' : 'words'} in this session
        {s.newly_mastered.length ? ` · ${s.newly_mastered.length} newly mastered` : ''}
      </AppText>
      {localOnly ? (
        <AppText variant="caption" color={colors.onWarningSoft} style={{ marginTop: 8 }}>
          Your answers are saved. The summary could not be loaded from the server, so it shows what this device recorded.
        </AppText>
      ) : null}

      {today ? (
        <View style={styles.today} testID="session-today">
          <AppText variant="label" color={colors.onSurfaceTertiary}>Today so far</AppText>
          <AppText variant="bodyStrong" style={{ marginTop: 4 }}>
            {goalProgress(today).complete ? "Today's goal is done" : goalLabel(goalProgress(today))}
          </AppText>
          <ProgressBar value={goalProgress(today).fraction} style={{ marginTop: 8, marginBottom: 6 }}
            accessibilityLabel={goalA11yLabel(goalProgress(today))} />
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
          <Button key={a.testID} label={a.label} onPress={a.onPress} testID={a.testID} variant={i === 0 ? 'primary' : 'secondary'} />
        ))}
        <Button label="Done" variant="ghost" onPress={onDone} testID="session-done-button" />
      </View>
    </View>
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
  hero: {
    borderRadius: t.radius.lg,
    padding: t.spacing.xl,
  },
  stats: {
    flexDirection: 'row', marginTop: t.spacing.lg, marginBottom: t.spacing.sm,
    backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.lg,
    paddingVertical: t.spacing.lg, paddingHorizontal: t.spacing.md,
  },
  today: {
    marginTop: t.spacing.lg, padding: t.spacing.lg,
    backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.lg,
  },
  divider: { width: 1, backgroundColor: t.colors.divider, marginHorizontal: t.spacing.md },
  groupHead: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 8 },
  list: {
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary, overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 56, paddingVertical: 8 },
  rowDivider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
