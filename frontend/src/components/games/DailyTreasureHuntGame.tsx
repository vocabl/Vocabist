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
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onAllSolved: () => void;
};

const _nowMs = () => Date.now();

export function DailyTreasureHuntGame({ treasures, dailyKeyUtc, paused, onAttempt, onAllSolved }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [idx, setIdx] = useState(0);
  const [guess, setGuess] = useState('');
  const [hintsShown, setHintsShown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; expected?: string } | null>(null);
  const startRef = useRef(0);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const current = treasures[idx];

  useEffect(() => {
    startRef.current = _nowMs();
  }, [idx]);

  useEffect(() => () => {
    if (nextTimer.current) clearTimeout(nextTimer.current);
  }, []);

  if (!current) return null;

  const submit = async () => {
    if (busy || paused || !guess.trim() || feedback) return;
    setBusy(true);
    try {
      const now = _nowMs();
      const elapsed = startRef.current ? Math.max(0, now - startRef.current) : 0;
      const res = await onAttempt(current.item_id, guess.trim(), elapsed);
      setFeedback({ ok: res.correct, expected: res.expected ? String(res.expected) : undefined });
      if (nextTimer.current) clearTimeout(nextTimer.current);
      nextTimer.current = setTimeout(() => {
        setFeedback(null);
        setBusy(false);
        if (idx + 1 >= treasures.length) onAllSolved();
        else {
          setGuess('');
          setHintsShown(0);
          setIdx((n) => n + 1);
        }
      }, 800);
    } catch {
      setBusy(false);
    }
  };

  return (
    <View style={styles.wrap} testID="daily-treasure-hunt-game">
      <View style={styles.card}>
        <AppText variant="caption" color={colors.muted}>
          Daily Hunt{dailyKeyUtc ? ` · ${dailyKeyUtc} (UTC)` : ''} · Word {idx + 1} / {treasures.length}
        </AppText>
        <AppText variant="heading" style={{ marginTop: 8 }}>{current.clue}</AppText>
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
          {current.letter_count} letters
        </AppText>
        {current.hints.slice(0, hintsShown).map((h, i) => (
          <AppText key={i} variant="caption" color={colors.brand} style={{ marginTop: 6 }}>
            Hint {i + 1}: {h}
          </AppText>
        ))}
        {hintsShown < current.hints.length ? (
          <Pressable onPress={() => setHintsShown((c) => c + 1)} style={{ marginTop: 10 }}>
            <AppText variant="caption" color={colors.brand}>Reveal hint ({hintsShown}/{current.hints.length})</AppText>
          </Pressable>
        ) : null}
      </View>
      <TextInput
        value={guess}
        onChangeText={setGuess}
        placeholder="Type the vocabulary word..."
        placeholderTextColor={colors.muted}
        autoCapitalize="none"
        style={styles.input}
        accessibilityLabel="Enter your word guess"
      />
      <Button label="Submit Discovery" disabled={!guess.trim() || busy || paused} onPress={submit} />
      {feedback ? (
        <AppText variant="caption" color={feedback.ok ? colors.success : colors.error}>
          {feedback.ok ? 'Found it!' : `Answer: ${feedback.expected ?? ''}`}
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
