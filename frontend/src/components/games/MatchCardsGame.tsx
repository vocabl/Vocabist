import React, { useRef, useState } from 'react';
import { Pressable, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { Platform } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

type MatchCard = { card_id: string; pair_id: string; text: string; kind: string };

export function MatchCardsGame({
  words,
  definitions,
  paused,
  onAttempt,
  onHint,
  onAllSolved,
}: {
  words: MatchCard[];
  definitions: MatchCard[];
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onHint: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [selectedWord, setSelectedWord] = useState<string | null>(null);
  const [selectedDef, setSelectedDef] = useState<string | null>(null);
  const [matched, setMatched] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error' | 'info'; message: string } | null>(null);
  const turnStart = useRef(0);
  const busyRef = useRef(false);

  React.useEffect(() => {
    turnStart.current = Date.now();
  }, []);

  const tryMatch = async (wPairId: string, dPairId: string, clickedAt: number) => {
    if (busyRef.current || paused) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const elapsed = Math.max(0, clickedAt - turnStart.current);
      const res = await onAttempt(wPairId, dPairId, elapsed);
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(
          res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
        ).catch(() => {});
      }
      if (res.correct) {
        const next = new Set(matched);
        next.add(wPairId);
        setMatched(next);
        setFeedback({ tone: 'success', message: `Matched! +${res.score_delta} pts` });
        if (next.size >= words.length) {
          onAllSolved();
        }
      } else {
        setFeedback({ tone: 'error', message: 'Not a match — check the meaning and try again.' });
      }
    } catch {
      setFeedback({ tone: 'error', message: 'Network error — please try that pair again.' });
    } finally {
      setSelectedWord(null);
      setSelectedDef(null);
      turnStart.current = clickedAt;
      busyRef.current = false;
      setBusy(false);
    }
  };

  const tapWord = (pairId: string, clickedAt: number) => {
    if (paused || busyRef.current || matched.has(pairId)) return;
    setSelectedWord(pairId);
    if (selectedDef) tryMatch(pairId, selectedDef, clickedAt);
  };

  const tapDef = (pairId: string, clickedAt: number) => {
    if (paused || busyRef.current || matched.has(pairId)) return;
    setSelectedDef(pairId);
    if (selectedWord) tryMatch(selectedWord, pairId, clickedAt);
  };

  const askHint = async () => {
    const firstOpen = words.find((w) => !matched.has(w.pair_id));
    if (!firstOpen || paused || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const text = await onHint(firstOpen.pair_id);
      setSelectedWord(firstOpen.pair_id);
      if (text) setFeedback({ tone: 'info', message: `Hint: ${text}` });
    } catch {
      setFeedback({ tone: 'error', message: 'Could not load hint right now.' });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  return (
    <View style={styles.wrap} testID="game-match-cards">
      <View style={styles.topRow}>
        <AppText size={13} color={colors.muted}>Select a word and its matching meaning.</AppText>
        <Pressable
          onPress={askHint}
          disabled={paused || busy}
          style={[styles.hintBtn, (paused || busy) && { opacity: 0.5 }]}
          testID="match-hint-button"
          accessibilityRole="button"
          accessibilityLabel="Get a hint"
        >
          <Icon name="lightbulb-outline" size={15} color={colors.accent} />
          <AppText size={12} weight="medium" color={colors.brand}>Hint</AppText>
        </Pressable>
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      <View style={styles.columns}>
        <View style={styles.col}>
          <AppText variant="overline" color={colors.muted} style={styles.colLabel}>Words</AppText>
          {words.map((w) => {
            const done = matched.has(w.pair_id);
            const active = selectedWord === w.pair_id;
            return (
              <Pressable
                key={w.card_id}
                disabled={done || paused || busy}
                onPress={() => tapWord(w.pair_id, Date.now())}
                testID={`match-word-${w.pair_id}`}
                accessibilityRole="button"
                accessibilityState={{ selected: active, disabled: done || paused || busy }}
                style={[styles.card, active && styles.cardActive, done && styles.cardDone]}
              >
                <AppText weight="semibold" size={14} color={done ? colors.success : colors.onSurface}>
                  {w.text}
                </AppText>
              </Pressable>
            );
          })}
        </View>

        <View style={[styles.col, { flex: 1.35 }]}>
          <AppText variant="overline" color={colors.muted} style={styles.colLabel}>Meanings</AppText>
          {definitions.map((d) => {
            const done = matched.has(d.pair_id);
            const active = selectedDef === d.pair_id;
            return (
              <Pressable
                key={d.card_id}
                disabled={done || paused || busy}
                onPress={() => tapDef(d.pair_id, Date.now())}
                testID={`match-def-${d.pair_id}`}
                accessibilityRole="button"
                accessibilityState={{ selected: active, disabled: done || paused || busy }}
                style={[styles.card, active && styles.cardActive, done && styles.cardDone]}
              >
                <AppText size={12} color={done ? colors.success : colors.onSurfaceTertiary} style={{ lineHeight: 17 }}>
                  {d.text}
                </AppText>
              </Pressable>
            );
          })}
        </View>
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 10, paddingVertical: t.spacing.md },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  hintBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    paddingHorizontal: 10, paddingVertical: 6, borderRadius: 14,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  columns: { flexDirection: 'row', gap: 10 },
  col: { flex: 1, gap: 8 },
  colLabel: { marginBottom: 2 },
  card: {
    minHeight: 58, justifyContent: 'center',
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.md, padding: 10,
  },
  cardActive: { borderColor: t.colors.accent, borderWidth: 2, backgroundColor: t.colors.warningSoft },
  cardDone: { borderColor: t.colors.success, backgroundColor: t.colors.successSoft, opacity: 0.72 },
}));
