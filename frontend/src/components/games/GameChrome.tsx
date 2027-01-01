import React from 'react';
import { Modal, Pressable, View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { useReducedMotion } from 'react-native-reanimated';
import { difficultyLabel, formatDuration, type GameSessionSummary } from '@/src/utils/games';

export function GameHUD({
  title,
  score,
  progressCurrent,
  progressTotal,
  streak,
  paused,
  onBack,
  onTogglePause,
  extraRight,
}: {
  title: string;
  score: number;
  progressCurrent: number;
  progressTotal: number;
  streak?: number;
  paused?: boolean;
  onBack: () => void;
  onTogglePause?: () => void;
  extraRight?: React.ReactNode;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const frac = progressTotal > 0 ? Math.min(1, progressCurrent / progressTotal) : 0;

  return (
    <View style={styles.hud}>
      <View style={styles.hudTop}>
        <Pressable onPress={onBack} hitSlop={10} accessibilityRole="button" accessibilityLabel="Exit game" style={styles.iconBtn} testID="game-back">
          <Icon name="close" size={22} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <AppText weight="semibold" size={15} numberOfLines={1}>{title}</AppText>
          <AppText size={11} color={colors.muted}>{`${progressCurrent} of ${progressTotal} complete`}</AppText>
        </View>
        {extraRight}
        <View style={styles.scorePill} testID="game-score" accessibilityLabel={`Score ${score}`}>
          <Icon name="star-four-points" size={13} color={colors.accent} />
          <AppText weight="semibold" size={13} color={colors.brand}>{String(score)}</AppText>
        </View>
        {onTogglePause ? (
          <Pressable onPress={onTogglePause} hitSlop={8} accessibilityRole="button" accessibilityLabel={paused ? 'Resume' : 'Pause'} style={styles.iconBtn} testID="game-pause-toggle">
            <Icon name={paused ? 'play' : 'pause'} size={20} color={colors.onSurface} />
          </Pressable>
        ) : null}
      </View>
      <ProgressBar value={frac} accessibilityLabel={`Progress ${progressCurrent} of ${progressTotal}`} />
      {streak && streak >= 2 ? (
        <AppText size={11} weight="medium" color={colors.accent} style={{ marginTop: 4 }}>{`${streak} in a row`}</AppText>
      ) : null}
    </View>
  );
}

export function GameFeedbackBanner({
  tone,
  message,
}: {
  tone: 'success' | 'error' | 'info';
  message: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const bg = tone === 'success' ? colors.successSoft : tone === 'error' ? colors.errorSoft : colors.neutralSoft;
  const fg = tone === 'success' ? colors.success : tone === 'error' ? colors.onErrorSoft : colors.onSurfaceTertiary;
  return (
    <View style={[styles.banner, { backgroundColor: bg }]} testID="game-feedback-banner" accessibilityLiveRegion="polite">
      <AppText size={13} weight="medium" color={fg}>{message}</AppText>
    </View>
  );
}

export function GamePauseModal({
  visible,
  onResume,
  onQuit,
}: {
  visible: boolean;
  onResume: () => void;
  onQuit: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reduced = useReducedMotion();
  return (
    <Modal visible={visible} transparent animationType={reduced ? 'none' : 'fade'} onRequestClose={onResume}>
      <View style={styles.backdrop}>
        <View style={styles.modalCard} testID="game-pause-modal">
          <AppText variant="heading" style={{ textAlign: 'center' }}>Paused</AppText>
          <AppText size={13} color={colors.muted} style={{ textAlign: 'center', marginTop: 6 }}>
            Take your time — your session progress is kept on the server.
          </AppText>
          <View style={{ gap: 10, marginTop: 18 }}>
            <Button label="Resume game" icon="play" onPress={onResume} testID="game-resume-button" />
            <Button label="Exit to Games Hub" variant="secondary" onPress={onQuit} testID="game-exit-button" />
          </View>
        </View>
      </View>
    </Modal>
  );
}

export function GameCompletionView({
  summary,
  onReplay,
  onBackToHub,
  onAskRaman,
}: {
  summary: GameSessionSummary;
  onReplay: () => void;
  onBackToHub: () => void;
  onAskRaman?: (wordId?: string) => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const missed = summary.missed_word_ids ?? [];

  return (
    <View style={styles.completeWrap} testID="game-completion-view">
      <View style={styles.medalCircle}>
        <Icon name="trophy-outline" size={34} color={colors.accent} />
      </View>
      <AppText variant="display" style={{ textAlign: 'center' }}>Session complete</AppText>
      <AppText size={14} color={colors.muted} style={{ textAlign: 'center' }}>
        {`${summary.game_name ?? summary.game_id} · ${difficultyLabel(summary.difficulty)}`}
      </AppText>

      <View style={styles.summaryGrid}>
        <View style={styles.summaryBox}>
          <AppText weight="semibold" size={24} color={colors.brand}>{String(summary.score)}</AppText>
          <AppText size={11} color={colors.muted}>Score</AppText>
        </View>
        <View style={styles.summaryBox}>
          <AppText weight="semibold" size={24} color={colors.success}>{`${summary.accuracy}%`}</AppText>
          <AppText size={11} color={colors.muted}>Accuracy</AppText>
        </View>
        <View style={styles.summaryBox}>
          <AppText weight="semibold" size={24}>{formatDuration(summary.duration_ms)}</AppText>
          <AppText size={11} color={colors.muted}>Time</AppText>
        </View>
      </View>

      <View style={styles.detailCard}>
        <AppText size={13} color={colors.onSurfaceTertiary}>
          {`Correct: ${summary.correct_count} · Incorrect: ${summary.incorrect_count} · Best streak: ${summary.best_streak} · Hints: ${summary.hints_used}`}
        </AppText>
        <AppText size={11} color={colors.muted} style={{ marginTop: 8 }}>
          {summary.fsrs_note ?? 'Practice signals recorded. FSRS-6 alone controls review scheduling and MASTERED promotion.'}
        </AppText>
      </View>

      <View style={{ width: '100%', gap: 10, marginTop: 8 }}>
        <Button label="Play again" icon="replay" onPress={onReplay} testID="game-replay-button" />
        {onAskRaman && missed.length > 0 ? (
          <Button
            label="Review missed words with Raman"
            icon="book-education-outline"
            variant="secondary"
            onPress={() => onAskRaman(missed[0])}
            testID="game-ask-raman-button"
          />
        ) : null}
        <Button label="Back to Games Hub" variant="ghost" onPress={onBackToHub} testID="game-hub-return-button" />
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  hud: {
    paddingHorizontal: t.spacing.lg,
    paddingBottom: t.spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: t.colors.divider,
    backgroundColor: t.colors.surfaceSecondary,
    gap: 8,
  },
  hudTop: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  iconBtn: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center' },
  scorePill: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    paddingHorizontal: 10, paddingVertical: 5, borderRadius: 16,
    backgroundColor: t.colors.surfaceTertiary, borderWidth: 1, borderColor: t.colors.border,
  },
  banner: {
    borderRadius: t.radius.md, paddingHorizontal: 14, paddingVertical: 10,
    marginVertical: 6,
  },
  backdrop: {
    flex: 1, backgroundColor: 'rgba(11, 37, 69, 0.55)',
    alignItems: 'center', justifyContent: 'center', padding: t.spacing.xl,
  },
  modalCard: {
    width: '100%', maxWidth: 360, backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.xl,
  },
  completeWrap: {
    flex: 1, alignItems: 'center', paddingHorizontal: t.spacing.xl,
    paddingTop: t.spacing.xl, gap: 12,
  },
  medalCircle: {
    width: 68, height: 68, borderRadius: 34,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.accent, alignItems: 'center', justifyContent: 'center',
  },
  summaryGrid: { flexDirection: 'row', gap: 10, width: '100%', marginTop: 6 },
  summaryBox: {
    flex: 1, alignItems: 'center', backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    paddingVertical: 14, gap: 2,
  },
  detailCard: {
    width: '100%', backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.md,
  },
}));
