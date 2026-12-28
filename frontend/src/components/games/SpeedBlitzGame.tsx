import React, { useEffect, useRef, useState } from 'react';
import { Platform, Pressable, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { ProgressBar } from '@/src/components/ProgressBar';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

type Question = {
  item_id: string;
  word_id: string;
  headword: string;
  part_of_speech?: string | null;
  prompt: string;
  options: string[];
  time_limit_s: number | null;
};

export function SpeedBlitzGame({
  questions,
  relaxed,
  paused,
  onAttempt,
  onAllSolved,
}: {
  questions: Question[];
  relaxed: boolean;
  paused: boolean;
  onAttempt: (itemId: string, answer: number, responseMs: number) => Promise<AttemptResult>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; message: string } | null>(null);
  const current = questions[index];
  const [timeLeft, setTimeLeft] = useState<number>(current?.time_limit_s ?? 12);
  const qStart = useRef(Date.now());
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (nextTimer.current) clearTimeout(nextTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!current) return;
    setTimeLeft(current.time_limit_s ?? 12);
    setPicked(null);
    setFeedback(null);
    qStart.current = Date.now();
  }, [index, current?.item_id]);

  useEffect(() => {
    if (relaxed || paused || busy || !current || !current.time_limit_s) return;
    const id = setInterval(() => {
      setTimeLeft((prev) => {
        if (prev <= 1) {
          clearInterval(id);
          submit(-1, true);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [index, relaxed, paused, busy, current?.item_id]);

  const submit = async (optionIdx: number, isTimeout = false) => {
    if (!current || busy || paused) return;
    setBusy(true);
    setPicked(optionIdx);
    const elapsed = Math.max(0, Date.now() - qStart.current);
    try {
      const res = await onAttempt(current.item_id, optionIdx, elapsed);
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(
          res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
        ).catch(() => {});
      }
      setFeedback(
        isTimeout
          ? { tone: 'error', message: `Time's up! Correct: ${res.expected ?? ''}` }
          : res.correct
            ? { tone: 'success', message: `Correct! +${res.score_delta} pts` }
            : { tone: 'error', message: `Missed. Correct: ${res.expected ?? ''}` },
      );
      nextTimer.current = setTimeout(() => {
        if (index + 1 >= questions.length) {
          onAllSolved();
        } else {
          setIndex((i) => i + 1);
        }
        setBusy(false);
      }, 900);
    } catch {
      setBusy(false);
    }
  };

  if (!current) return null;
  const timeFrac = current.time_limit_s ? Math.max(0, timeLeft / current.time_limit_s) : 1;

  return (
    <View style={styles.wrap} testID="game-speed-blitz">
      {!relaxed && current.time_limit_s ? (
        <View style={{ gap: 4 }}>
          <View style={styles.timerHead}>
            <AppText size={12} color={colors.muted}>Time remaining</AppText>
            <AppText size={13} weight="semibold" color={timeLeft <= 3 ? colors.error : colors.brand}>{`${timeLeft}s`}</AppText>
          </View>
          <ProgressBar value={timeFrac} accessibilityLabel={`${timeLeft} seconds left`} />
        </View>
      ) : (
        <AppText size={12} color={colors.muted}>Relaxed mode — untimed, focused on accuracy.</AppText>
      )}

      <View style={styles.wordCard}>
        <AppText variant="display" style={{ textAlign: 'center' }}>{current.headword}</AppText>
        {current.part_of_speech ? (
          <AppText size={12} color={colors.muted} style={{ textAlign: 'center', marginTop: 4 }}>{current.part_of_speech}</AppText>
        ) : null}
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      <View style={{ gap: 10 }}>
        {current.options.map((opt, i) => (
          <Pressable
            key={i}
            disabled={busy || paused}
            onPress={() => submit(i)}
            testID={`blitz-option-${i}`}
            style={[styles.opt, picked === i && styles.optPicked]}
          >
            <AppText size={14} style={{ lineHeight: 20 }}>{opt}</AppText>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingVertical: t.spacing.md },
  timerHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  wordCard: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.xl,
  },
  opt: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.lg,
  },
  optPicked: { borderColor: t.colors.accent, borderWidth: 2, backgroundColor: t.colors.warningSoft },
}));
