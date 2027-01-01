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
  const [timeoutFailed, setTimeoutFailed] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; message: string } | null>(null);
  const current = questions[index];
  const [timeLeft, setTimeLeft] = useState<number>(current?.time_limit_s ?? 12);
  const qStart = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);
  const submitRef = useRef<(optionIdx: number, isTimeout?: boolean) => Promise<void>>(async () => {});

  useEffect(() => {
    qStart.current = Date.now();
    return () => {
      if (nextTimer.current) clearTimeout(nextTimer.current);
    };
  }, []);

  useEffect(() => {
    if (paused && nextTimer.current) {
      clearTimeout(nextTimer.current);
      nextTimer.current = null;
    } else if (!paused && pendingAdvanceRef.current) {
      const fn = pendingAdvanceRef.current;
      pendingAdvanceRef.current = null;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        fn();
      }, 250);
    }
  }, [paused]);

  const submit = async (optionIdx: number, isTimeout = false) => {
    if (!current || busyRef.current || paused) return;
    busyRef.current = true;
    setBusy(true);
    setTimeoutFailed(false);
    setPicked(optionIdx);
    const nowMs = Date.now();
    const elapsed = Math.max(0, nowMs - (qStart.current || nowMs));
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
      const advance = () => {
        pendingAdvanceRef.current = null;
        if (index + 1 >= questions.length) {
          onAllSolved();
        } else {
          const nextQ = questions[index + 1];
          setIndex((i) => i + 1);
          setTimeLeft(nextQ?.time_limit_s ?? 12);
          setPicked(null);
          setFeedback(null);
          setTimeoutFailed(false);
          qStart.current = Date.now();
        }
        busyRef.current = false;
        setBusy(false);
      };
      pendingAdvanceRef.current = advance;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 900);
    } catch {
      busyRef.current = false;
      setBusy(false);
      if (isTimeout) setTimeoutFailed(true);
      setFeedback({ tone: 'error', message: 'Network error — tap an option to retry.' });
    }
  };

  useEffect(() => {
    submitRef.current = submit;
  });

  useEffect(() => {
    if (relaxed || paused || busy || timeoutFailed || !current || !current.time_limit_s) return;
    if (timeLeft <= 0) return;
    const id = setInterval(() => {
      setTimeLeft((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => clearInterval(id);
  }, [index, relaxed, paused, busy, timeoutFailed, current, timeLeft]);

  useEffect(() => {
    if (relaxed || paused || busy || timeoutFailed || !current || !current.time_limit_s) return;
    if (timeLeft === 0) {
      submitRef.current(-1, true);
    }
  }, [timeLeft, relaxed, paused, busy, timeoutFailed, current]);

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
