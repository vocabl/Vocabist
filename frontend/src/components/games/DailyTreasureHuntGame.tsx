import React, { useEffect, useRef, useState } from 'react';
import { Pressable, TextInput, View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import type { AttemptResult } from '@/src/utils/games';

export type TreasureItem = {
  item_id: string;
  word_id: string;
  clue: string;
  letter_count: number;
  hints: string[];
};

type Props = {
  treasures: TreasureItem[];
  dailyKeyUtc?: string;
  resetAtUtc?: string;
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onHint?: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
};

const _nowMs = () => Date.now();

export function DailyTreasureHuntGame({ treasures, dailyKeyUtc, resetAtUtc, paused, onAttempt, onHint, onAllSolved }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [idx, setIdx] = useState(0);
  const [guess, setGuess] = useState('');
  const [hintsShown, setHintsShown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; expected?: string; error?: string } | null>(null);
  const startRef = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);
  const current = treasures[idx];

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

  if (!current) return null;

  const submit = async () => {
    if (busyRef.current || paused || !guess.trim() || feedback) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const now = _nowMs();
      const elapsed = startRef.current ? Math.max(0, now - startRef.current) : 0;
      const res = await onAttempt(current.item_id, guess.trim(), elapsed);
      setFeedback({ ok: res.correct, expected: res.expected ? String(res.expected) : undefined });
      const advance = () => {
        pendingAdvanceRef.current = null;
        setFeedback(null);
        busyRef.current = false;
        setBusy(false);
        if (idx + 1 >= treasures.length) onAllSolved();
        else {
          setGuess('');
          setHintsShown(0);
          setIdx((n) => n + 1);
        }
      };
      pendingAdvanceRef.current = advance;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 800);
    } catch {
      busyRef.current = false;
      setBusy(false);
      setFeedback({ ok: false, error: 'Network error — please try submitting again.' });
    }
  };

  const revealHint = async () => {
    if (paused || busyRef.current || hintsShown >= current.hints.length) return;
    if (onHint) {
      busyRef.current = true;
      setBusy(true);
      try {
        await onHint(current.item_id);
      } catch {
        /* still reveal local hint even if hint tracking fails transiently */
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    }
    setHintsShown((c) => Math.min(current.hints.length, c + 1));
  };

  return (
    <View style={styles.wrap} testID="daily-treasure-hunt-game">
      <View style={styles.card}>
        <AppText variant="caption" color={colors.muted}>
          {`Daily Hunt${dailyKeyUtc ? ` · ${dailyKeyUtc} (UTC)` : ''} · Word ${idx + 1} / ${treasures.length}`}
        </AppText>
        <AppText variant="heading" style={{ marginTop: 8 }}>{current.clue}</AppText>
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
          {`${current.letter_count} letters · Resets daily at 00:00 UTC`}
        </AppText>
        {resetAtUtc ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>
            {`Next reset: ${resetAtUtc.replace('T', ' ').replace(':00Z', ' UTC')}`}
          </AppText>
        ) : null}
        {current.hints.slice(0, hintsShown).map((h, i) => (
          <AppText key={i} variant="caption" color={colors.brand} style={{ marginTop: 6 }}>
            {`Hint ${i + 1}: ${h}`}
          </AppText>
        ))}
        {hintsShown < current.hints.length ? (
          <Pressable
            onPress={revealHint}
            disabled={paused || busy}
            style={{ marginTop: 10 }}
            accessibilityRole="button"
            accessibilityLabel={`Reveal hint ${hintsShown + 1} of ${current.hints.length}`}
            testID="treasure-hint-button"
          >
            <AppText variant="caption" color={colors.brand}>{`Reveal hint (${hintsShown}/${current.hints.length})`}</AppText>
          </Pressable>
        ) : null}
      </View>
      <TextInput
        value={guess}
        onChangeText={setGuess}
        placeholder="Type the vocabulary word..."
        placeholderTextColor={colors.muted}
        autoCapitalize="none"
        editable={!paused && !busy && !feedback}
        onSubmitEditing={submit}
        returnKeyType="done"
        style={styles.input}
        accessibilityLabel="Enter your word guess"
        testID="treasure-input"
      />
      <Button label="Submit Discovery" disabled={!guess.trim() || busy || paused || Boolean(feedback)} onPress={submit} testID="treasure-submit" />
      {feedback ? (
        <AppText variant="caption" color={feedback.ok ? colors.success : colors.error} accessibilityLiveRegion="polite">
          {feedback.error ? feedback.error : feedback.ok ? 'Found it!' : `Answer: ${feedback.expected ?? ''}`}
        </AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingTop: 12 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  input: { borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, paddingHorizontal: 14, paddingVertical: 12, color: t.colors.onSurface, backgroundColor: t.colors.surface },
}));
