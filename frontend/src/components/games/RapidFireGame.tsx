import React, { useEffect, useRef, useState } from 'react';
import { Pressable, View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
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
  const [feedback, setFeedback] = useState<{ ok: boolean; expected?: string } | null>(null);
  const startRef = useRef(0);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const current = rounds[idx];

  useEffect(() => {
    startRef.current = _nowMs();
  }, [idx]);

  useEffect(() => () => {
    if (nextTimer.current) clearTimeout(nextTimer.current);
  }, []);

  if (!current) return null;

  const choose = async (optIdx: number) => {
    if (busy || paused || feedback) return;
    setBusy(true);
    try {
      const now = _nowMs();
      const elapsed = startRef.current ? Math.max(0, now - startRef.current) : 0;
      const res = await onAttempt(current.item_id, optIdx, elapsed);
      setFeedback({ ok: res.correct, expected: res.expected ? String(res.expected) : undefined });
      if (nextTimer.current) clearTimeout(nextTimer.current);
      nextTimer.current = setTimeout(() => {
        setFeedback(null);
        setBusy(false);
        if (idx + 1 >= rounds.length) onAllSolved();
        else setIdx((n) => n + 1);
      }, 650);
    } catch {
      setBusy(false);
    }
  };

  return (
    <View style={styles.wrap} testID="rapid-fire-game">
      <View style={styles.card}>
        <AppText variant="caption" color={colors.muted}>
          {current.mode.replace(/_/g, ' ')} · Round {idx + 1} / {rounds.length}
        </AppText>
        <AppText variant="heading" style={{ marginTop: 8 }}>{current.prompt}</AppText>
      </View>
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
      {feedback ? (
        <AppText variant="caption" color={feedback.ok ? colors.success : colors.error}>
          {feedback.ok ? 'Correct!' : `Answer: ${feedback.expected ?? ''}`}
        </AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingTop: 12 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  option: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: 14 },
}));
