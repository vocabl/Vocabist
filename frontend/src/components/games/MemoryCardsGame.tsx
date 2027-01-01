import React, { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Animated, Platform, Pressable, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { canRevealMemoryCard, type AttemptResult } from '@/src/utils/games';
import { GameFeedbackBanner } from './GameChrome';

type MemCard = { card_id: string; pair_id: string; text: string; kind: 'word' | 'definition' };

export function MemoryCardsGame({
  cards,
  totalPairs,
  paused,
  onAttempt,
  onHint,
  onAllSolved,
}: {
  cards: MemCard[];
  totalPairs: number;
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onHint: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [openIds, setOpenIds] = useState<string[]>([]);
  const [matched, setMatched] = useState<Set<string>>(() => new Set());
  const [locked, setLocked] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error' | 'info'; message: string } | null>(null);
  const [reduceMotion, setReduceMotion] = useState(false);
  const flipTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingFlipRef = useRef<(() => void) | null>(null);
  const lockRef = useRef(false);
  const turnStart = useRef(0);
  const popAnims = useRef<Record<string, Animated.Value>>({});

  useEffect(() => {
    const anims = popAnims.current;
    turnStart.current = Date.now();
    AccessibilityInfo.isReduceMotionEnabled().then(setReduceMotion).catch(() => {});
    return () => {
      if (flipTimer.current) clearTimeout(flipTimer.current);
      Object.values(anims).forEach((v) => v.stopAnimation());
    };
  }, []);

  useEffect(() => {
    if (paused && flipTimer.current) {
      clearTimeout(flipTimer.current);
      flipTimer.current = null;
    } else if (!paused && pendingFlipRef.current) {
      const fn = pendingFlipRef.current;
      pendingFlipRef.current = null;
      flipTimer.current = setTimeout(() => {
        flipTimer.current = null;
        fn();
      }, reduceMotion ? 200 : 350);
    }
  }, [paused, reduceMotion]);

  const checkPair = async (firstCard: MemCard, card: MemCard, clickedAt: number) => {
    try {
      const elapsed = turnStart.current > 0 ? Math.max(0, clickedAt - turnStart.current) : 0;
      const res = await onAttempt(firstCard.pair_id, card.pair_id, elapsed);
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(
          res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
        ).catch(() => {});
      }

      if (res.correct) {
        const nextMatched = new Set(matched);
        nextMatched.add(firstCard.pair_id);
        setMatched(nextMatched);
        setOpenIds([]);
        lockRef.current = false;
        setLocked(false);
        turnStart.current = clickedAt;
        setFeedback({ tone: 'success', message: `Pair found! +${res.score_delta} pts` });
        // satisfying match pop (skipped when the learner prefers reduced motion)
        if (!reduceMotion) {
          const pop = new Animated.Value(1);
          popAnims.current[firstCard.pair_id] = pop;
          Animated.sequence([
            Animated.timing(pop, { toValue: 1.08, duration: 130, useNativeDriver: true }),
            Animated.spring(pop, { toValue: 1, useNativeDriver: true }),
          ]).start();
        }
        if (nextMatched.size >= totalPairs) onAllSolved();
      } else {
        setFeedback({ tone: 'error', message: 'Not a pair — remember those positions.' });
        const flipBack = () => {
          pendingFlipRef.current = null;
          setOpenIds([]);
          lockRef.current = false;
          setLocked(false);
          turnStart.current = Date.now();
        };
        pendingFlipRef.current = flipBack;
        flipTimer.current = setTimeout(() => {
          flipTimer.current = null;
          flipBack();
        }, reduceMotion ? 350 : 750);
      }
    } catch {
      setOpenIds([]);
      lockRef.current = false;
      setLocked(false);
      setFeedback({ tone: 'error', message: 'Network error — please flip that pair again.' });
    }
  };

  const reveal = (card: MemCard, clickedAt: number) => {
    if (paused || lockRef.current) return;
    if (!canRevealMemoryCard(openIds, matched, card.card_id, card.pair_id, locked, 2)) return;

    const nextOpen = [...openIds, card.card_id];
    setOpenIds(nextOpen);
    if (nextOpen.length < 2) return;

    lockRef.current = true;
    setLocked(true);
    const firstCard = cards.find((c) => c.card_id === nextOpen[0]);
    if (!firstCard) {
      setOpenIds([]);
      lockRef.current = false;
      setLocked(false);
      return;
    }

    void checkPair(firstCard, card, clickedAt);
  };

  const askHint = async () => {
    const target = cards.find((c) => !matched.has(c.pair_id) && c.kind === 'word');
    if (!target || lockRef.current || paused) return;
    lockRef.current = true;
    setLocked(true);
    try {
      const text = await onHint(target.pair_id);
      if (text) setFeedback({ tone: 'info', message: `Hint: ${text}` });
    } catch {
      setFeedback({ tone: 'error', message: 'Could not load hint right now.' });
    } finally {
      lockRef.current = false;
      setLocked(false);
    }
  };

  const colWidth = cards.length <= 8 ? '48%' : '31.5%';

  return (
    <View style={styles.wrap} testID="game-memory-cards">
      <View style={styles.topRow}>
        <AppText size={13} color={colors.muted}>Tap two cards to uncover matching pairs.</AppText>
        <Pressable
          onPress={askHint}
          disabled={paused || locked}
          style={[styles.hintBtn, (paused || locked) && { opacity: 0.5 }]}
          testID="memory-hint-button"
          accessibilityRole="button"
          accessibilityLabel="Get a hint"
        >
          <Icon name="lightbulb-outline" size={15} color={colors.accent} />
          <AppText size={12} weight="medium" color={colors.brand}>Hint</AppText>
        </Pressable>
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      <View style={styles.grid}>
        {cards.map((card) => {
          const isMatched = matched.has(card.pair_id);
          const isOpen = openIds.includes(card.card_id) || isMatched;
          const pop = popAnims.current[card.pair_id];
          return (
            <Pressable
              key={card.card_id}
              onPress={() => reveal(card, Date.now())}
              disabled={isMatched || locked || paused}
              accessibilityRole="button"
              accessibilityLabel={isOpen ? card.text : 'Face-down vocabulary card'}
              testID={`memory-card-${card.card_id}`}
              style={({ pressed }) => [
                styles.tile,
                { width: colWidth as any },
                isOpen ? styles.tileOpen : styles.tileHidden,
                isMatched && styles.tileMatched,
                pressed && !isMatched && styles.tilePressed,
                pop ? { transform: [{ scale: pop }] } : null,
              ]}
            >
              {isOpen ? (
                <AppText
                  size={card.kind === 'word' ? 13 : 10}
                  weight={card.kind === 'word' ? 'semibold' : 'regular'}
                  color={isMatched ? colors.success : colors.onSurface}
                  numberOfLines={4}
                  style={{ textAlign: 'center', lineHeight: 14 }}
                >
                  {card.text}
                </AppText>
              ) : (
                <Icon name="cards-outline" size={22} color={colors.accent} />
              )}
            </Pressable>
          );
        })}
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
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, justifyContent: 'space-between' },
  tile: {
    minHeight: 88, borderRadius: t.radius.md, borderWidth: 1,
    alignItems: 'center', justifyContent: 'center', padding: 8,
  },
  tileHidden: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  tileOpen: { backgroundColor: t.colors.surfaceSecondary, borderColor: t.colors.accent, borderWidth: 2 },
  tileMatched: { backgroundColor: t.colors.successSoft, borderColor: t.colors.success, opacity: 0.78 },
  tilePressed: { opacity: 0.85, transform: [{ scale: 0.97 }] },
}));
