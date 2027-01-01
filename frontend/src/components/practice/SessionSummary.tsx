import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Button } from '../Button';
import { Icon } from '../Icon';
import { RevealBlock } from '../Motion';
import { RamanMascot } from '../raman/RamanMascot';
import { notCountedLine, type ServerSummary } from '@/src/utils/practiceSession';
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
  /** Scored questions skipped in this run without a recorded answer (not in the numbers). */
  notCounted?: number;
};

/** End-of-session summary built from recorded answers only. */
export function SessionSummary({ title, summary: s, localOnly, actions, onDone, onOpenWord, extra, today, notCounted = 0 }: Props) {
  const styles = useStyles();
  const { colors, stage } = useTheme();
  const wordsList = s.words ?? [];
  const newlyMastered = s.newly_mastered ?? [];
  const needs = wordsList.filter((w) => w.needs_review);
  const improved = wordsList.filter((w) => w.improved && !w.needs_review);
  const hasMastered = newlyMastered.length > 0;

  return (
    <View testID="session-summary">
      <RevealBlock step={0}>
        <View style={[styles.hero, { backgroundColor: stage.heroBg }]}>
          <View style={[styles.heroHead, { justifyContent: 'space-between', alignItems: 'center' }]}>
            <View style={{ flex: 1 }}>
              <View style={[styles.heroBadge, { backgroundColor: stage.heroProgress, alignSelf: 'flex-start' }]}>
                <Icon name={hasMastered ? 'star' : 'check'} size={14} color="#1A1714" />
                <AppText variant="caption" weight="bold" color="#1A1714">
                  {hasMastered ? `${newlyMastered.length} newly mastered` : 'Session complete'}
                </AppText>
              </View>
              <AppText variant="display" color={stage.heroInk} accessibilityRole="header" style={{ marginTop: 10 }}>
                {title}
              </AppText>
              <AppText variant="caption" color={stage.heroMuted} style={{ marginTop: 4 }}>
                {s.words_practised} {s.words_practised === 1 ? 'word' : 'words'} in this session
              </AppText>
            </View>
            <RamanMascot
              size={66}
              state={hasMastered || (s.accuracy ?? 0) >= 80 ? 'achievement' : 'correct'}
              testID="session-summary-mascot"
            />
          </View>
        </View>
      </RevealBlock>

      <RevealBlock step={1}>
        <View style={styles.stats}>
          <Stat value={String(s.answered)} label={s.answered === 1 ? 'answer' : 'answers'} />
          <View style={styles.divider} />
          <Stat value={String(s.correct)} label="correct" tone={colors.success} />
          <View style={styles.divider} />
          <Stat value={s.accuracy == null ? '–' : `${s.accuracy}%`} label="accuracy" tone={colors.brand} />
        </View>
        {notCountedLine(notCounted) ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8, textAlign: 'center' }}
            testID="session-not-counted" accessibilityLiveRegion="polite">
            {notCountedLine(notCounted)}
          </AppText>
        ) : null}
      </RevealBlock>

      {hasMastered ? (
        <RevealBlock step={2}>
          <View style={[styles.masteredStrip, { backgroundColor: stage.wordBg, borderColor: stage.wordBorder }]} testID="session-newly-mastered">
            <AppText variant="overline" color={stage.wordInk}>Newly mastered words</AppText>
            <View style={styles.masteredChips}>
              {newlyMastered.map((word) => (
                <View key={word} style={[styles.masteredChip, { backgroundColor: colors.surface, borderColor: stage.wordBorder }]}>
                  <Icon name="check-circle" size={14} color={colors.success} />
                  <AppText variant="caption" weight="semibold" color={stage.wordInk}>{word}</AppText>
                </View>
              ))}
            </View>
          </View>
        </RevealBlock>
      ) : null}

      {localOnly ? (
        <AppText variant="caption" color={colors.onWarningSoft} style={{ marginTop: 8 }}>
          Your answers are saved. The summary could not be loaded from the server, so it shows what this device recorded.
        </AppText>
      ) : null}

      {today ? (
        <RevealBlock step={3}>
          <View style={styles.today} testID="session-today">
            <AppText variant="label" color={colors.onSurfaceTertiary}>Today so far</AppText>
            <AppText variant="bodyStrong" style={{ marginTop: 4 }}>
              {goalProgress(today).complete ? "Today's goal is done" : goalLabel(goalProgress(today))}
            </AppText>
            <ProgressBar value={goalProgress(today).fraction} style={{ marginTop: 8, marginBottom: 6 }}
              accessibilityLabel={goalA11yLabel(goalProgress(today))} />
            <DayMetrics today={today.today} testID="session-day-metrics" />
          </View>
        </RevealBlock>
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

function Stat({ value, label, tone }: { value: string; label: string; tone?: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <AppText variant="title" color={tone ?? colors.onSurface}>{value}</AppText>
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
  heroHead: { flexDirection: 'row', alignItems: 'center' },
  heroBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
  },
  stats: {
    flexDirection: 'row', marginTop: t.spacing.lg, marginBottom: t.spacing.sm,
    backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.lg,
    paddingVertical: t.spacing.lg, paddingHorizontal: t.spacing.md,
  },
  masteredStrip: {
    marginTop: t.spacing.sm,
    padding: t.spacing.md,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    gap: 8,
  },
  masteredChips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  masteredChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: t.radius.pill,
    borderWidth: 1,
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
