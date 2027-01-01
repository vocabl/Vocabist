import React, { useEffect, useRef, useState } from 'react';
import { Pressable, View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { ProgressBar } from '@/src/components/ProgressBar';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

export type RapidFireRound = {
  item_id: string;
  word_id: string;
  mode: 'meaning_to_word' | 'synonym_antonym' | 'contextual_mcq';
  prompt: string;
  options: string[];
  seconds_limit: number | null;
};

type Props = {
  rounds: RapidFireRound[];
  paused: boolean;
  onAttempt: (itemId: string, answer: number, responseMs: number) => Promise<AttemptResult>;
  onAllSolved: () => void;
};

const _nowMs = () => Date.now();

export function RapidFireGame({ rounds, paused, onAttempt, onAllSolved }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [idx, setIdx] = useState(0);
  const [busy, setBusy] = useState(false);
  const [timedOutFailed, setTimedOutFailed] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; message: string } | null>(null);
  const current = rounds[idx];
  const [timeLeft, setTimeLeft] = useState<number>(current?.seconds_limit ?? 0);
  const startRef = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);
  const chooseRef = useRef<(optIdx: number, isTimeout?: boolean) => Promise<void>>(async () => {});

  useEffect(() => {
    startRef.current = _nowMs();
  }, [idx]);

  useEffect(() => () => {
    if (nextTimer.current) clearTimeout(nextTimer.current);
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

  const choose = async (optIdx: number, isTimeout = false) => {
    if (!current || busyRef.current || paused || feedback) return;
    busyRef.current = true;
    setBusy(true);
    setTimedOutFailed(false);
    try {
      const now = _nowMs();
      const elapsed = startRef.current ? Math.max(0, now - startRef.current) : 0;
      const res = await onAttempt(current.item_id, optIdx, elapsed);
      setFeedback(
        isTimeout
          ? { tone: 'error', message: `Time's up! Answer: ${res.expected ?? ''}` }
          : res.correct
            ? { tone: 'success', message: `Correct! +${res.score_delta} pts` }
            : { tone: 'error', message: `Answer: ${res.expected ?? ''}` },
      );
      const advance = () => {
        pendingAdvanceRef.current = null;
        setFeedback(null);
        setTimedOutFailed(false);
        busyRef.current = false;
        setBusy(false);
        if (idx + 1 >= rounds.length) onAllSolved();
        else {
          setTimeLeft(rounds[idx + 1]?.seconds_limit ?? 0);
          setIdx((n) => n + 1);
        }
      };
      pendingAdvanceRef.current = advance;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 700);
    } catch {
      busyRef.current = false;
      setBusy(false);
      if (isTimeout) setTimedOutFailed(true);
      setFeedback({ tone: 'error', message: 'Network error — tap an option to retry.' });
    }
  };

  useEffect(() => {
    chooseRef.current = choose;
  });

  // Separate countdown interval from timeout invocation (never call side effects inside state updater)
  useEffect(() => {
    if (paused || busy || !current?.seconds_limit || timedOutFailed || feedback) return;
    if (timeLeft <= 0) return;
    const id = setInterval(() => {
      setTimeLeft((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => clearInterval(id);
  }, [idx, paused, busy, current, timedOutFailed, feedback, timeLeft]);

  useEffect(() => {
    if (!current?.seconds_limit || paused || busy || timedOutFailed || feedback) return;
    if (timeLeft === 0) {
      chooseRef.current(-1, true);
    }
  }, [timeLeft, current, paused, busy, timedOutFailed, feedback]);

  if (!current) return null;
  const timeFrac = current.seconds_limit ? Math.max(0, timeLeft / current.seconds_limit) : 1;

  return (
    <View style={styles.wrap} testID="rapid-fire-game">
      {current.seconds_limit ? (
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

      <View style={styles.card}>
        <AppText variant="caption" color={colors.muted}>
          {`${current.mode.replace(/_/g, ' ')} · Round ${idx + 1} / ${rounds.length}`}
        </AppText>
        <AppText variant="heading" style={{ marginTop: 8 }}>{current.prompt}</AppText>
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      <View style={{ gap: 10 }}>
        {current.options.map((opt, optIdx) => (
          <Pressable
            key={`${current.item_id}-${optIdx}`}
            onPress={() => choose(optIdx)}
            disabled={busy || paused}
            style={styles.option}
            accessibilityRole="button"
            accessibilityLabel={opt}
          >
            <AppText variant="bodyStrong" color={colors.onSurface}>{opt}</AppText>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingTop: 12 },
  timerHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  option: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: 14 },
}));
