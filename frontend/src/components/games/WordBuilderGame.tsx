import React, { useRef, useState } from 'react';
import { Platform, Pressable, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

type Tile = { tile_id: string; letter: string };
type BuilderItem = {
  item_id: string;
  word_id: string;
  clue: string;
  part_of_speech?: string | null;
  length: number;
  tiles: Tile[];
};

export function WordBuilderGame({
  items,
  paused,
  onAttempt,
  onHint,
  onAllSolved,
}: {
  items: BuilderItem[];
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onHint: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [index, setIndex] = useState(0);
  const [pickedIds, setPickedIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error' | 'info'; message: string } | null>(null);
  const startRef = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);

  React.useEffect(() => {
    startRef.current = Date.now();
    return () => {
      if (nextTimer.current) clearTimeout(nextTimer.current);
    };
  }, []);

  React.useEffect(() => {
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

  const current = items[index];
  if (!current) return null;

  const builtWord = pickedIds
    .map((id) => current.tiles.find((t) => t.tile_id === id)?.letter ?? '')
    .join('');

  const tapTile = (tileId: string) => {
    if (paused || busyRef.current || pickedIds.includes(tileId)) return;
    if (Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    setPickedIds((prev) => [...prev, tileId]);
  };

  const removeLast = () => {
    if (paused || busyRef.current) return;
    setPickedIds((prev) => prev.slice(0, -1));
  };

  const clearAll = () => {
    if (paused || busyRef.current) return;
    setPickedIds([]);
  };

  const askHint = async () => {
    if (paused || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const text = await onHint(current.item_id);
      if (text) setFeedback({ tone: 'info', message: `Hint: ${text}` });
    } catch {
      setFeedback({ tone: 'error', message: 'Could not load hint right now.' });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const submit = async () => {
    if (paused || busyRef.current || builtWord.length < current.length) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const elapsed = Math.max(0, Date.now() - startRef.current);
      const res = await onAttempt(current.item_id, builtWord, elapsed);
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(
          res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
        ).catch(() => {});
      }
      setFeedback(
        res.correct
          ? { tone: 'success', message: `Exact match: ${res.expected}! +${res.score_delta} pts` }
          : { tone: 'error', message: `Not quite. The word was ${res.expected}.` },
      );
      const advance = () => {
        pendingAdvanceRef.current = null;
        if (index + 1 >= items.length) {
          onAllSolved();
        } else {
          setIndex((i) => i + 1);
          setPickedIds([]);
          setFeedback(null);
          startRef.current = Date.now();
        }
        busyRef.current = false;
        setBusy(false);
      };
      pendingAdvanceRef.current = advance;
      if (nextTimer.current) clearTimeout(nextTimer.current);
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 950);
    } catch {
      busyRef.current = false;
      setBusy(false);
      setFeedback({ tone: 'error', message: 'Network error — please tap Check word to retry.' });
    }
  };

  return (
    <View style={styles.wrap} testID="game-word-builder">
      <View style={styles.clueCard}>
        <AppText variant="overline" color={colors.muted}>
          {`${current.length} letters${current.part_of_speech ? ` · ${current.part_of_speech}` : ''}`}
        </AppText>
        <AppText size={15} style={{ marginTop: 6, lineHeight: 22 }}>{current.clue}</AppText>
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      {/* Answer slots */}
      <View style={styles.slots}>
        {Array.from({ length: current.length }).map((_, i) => {
          const ch = builtWord[i] ?? '';
          return (
            <View key={i} style={[styles.slot, ch && styles.slotFilled]}>
              <AppText weight="semibold" size={18} color={colors.brand}>{ch}</AppText>
            </View>
          );
        })}
      </View>

      {/* Shuffled letter bank */}
      <View style={styles.bank}>
        {current.tiles.map((t) => {
          const used = pickedIds.includes(t.tile_id);
          return (
            <Pressable
              key={t.tile_id}
              disabled={used || paused || busy}
              onPress={() => tapTile(t.tile_id)}
              testID={`builder-tile-${t.tile_id}`}
              style={({ pressed }) => [styles.tile, used && styles.tileUsed, pressed && !used && styles.tilePressed]}
            >
              <AppText weight="semibold" size={17} color={used ? colors.muted : colors.onSurface}>{t.letter}</AppText>
            </Pressable>
          );
        })}
      </View>

      <View style={styles.actionsRow}>
        <Pressable onPress={askHint} style={styles.utilBtn} testID="builder-hint-button">
          <Icon name="lightbulb-outline" size={15} color={colors.accent} />
          <AppText size={12} weight="medium">Hint</AppText>
        </Pressable>
        <Pressable onPress={removeLast} style={styles.utilBtn} testID="builder-backspace">
          <Icon name="backspace-outline" size={15} color={colors.onSurface} />
          <AppText size={12} weight="medium">Undo</AppText>
        </Pressable>
        <Pressable onPress={clearAll} style={styles.utilBtn} testID="builder-clear">
          <AppText size={12} weight="medium" color={colors.muted}>Clear</AppText>
        </Pressable>
      </View>

      <Button
        label="Check word"
        onPress={submit}
        disabled={builtWord.length < current.length || paused || busy}
        testID="builder-submit"
      />
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingVertical: t.spacing.md },
  clueCard: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg,
  },
  slots: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, justifyContent: 'center' },
  slot: {
    width: 36, height: 42, borderRadius: t.radius.sm, borderWidth: 1,
    borderColor: t.colors.borderStrong, backgroundColor: t.colors.surfaceTertiary,
    alignItems: 'center', justifyContent: 'center',
  },
  slotFilled: { borderColor: t.colors.brand, backgroundColor: t.colors.surfaceSecondary },
  bank: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, justifyContent: 'center', paddingVertical: 6 },
  tile: {
    width: 44, height: 46, borderRadius: t.radius.sm, borderWidth: 1,
    borderColor: t.colors.borderStrong, backgroundColor: t.colors.surfaceSecondary,
    alignItems: 'center', justifyContent: 'center',
  },
  tileUsed: { opacity: 0.25 },
  tilePressed: { opacity: 0.85, transform: [{ scale: 0.94 }] },
  actionsRow: { flexDirection: 'row', gap: 8, justifyContent: 'center' },
  utilBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    paddingHorizontal: 12, paddingVertical: 8, borderRadius: 14,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
}));
