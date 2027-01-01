import React, { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Animated, Platform, Pressable, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

type Wave = {
  item_id: string;
  word_id: string;
  headword: string;
  options: string[];
  fall_duration_ms: number;
};

const ARENA_HEIGHT = 200;

export function GravityChallengeGame({
  waves,
  initialLives,
  paused,
  onAttempt,
  onAllSolved,
}: {
  waves: Wave[];
  initialLives: number;
  paused: boolean;
  onAttempt: (itemId: string, answer: number, responseMs: number) => Promise<AttemptResult>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [index, setIndex] = useState(0);
  const [lives, setLives] = useState(initialLives);
  const [busy, setBusy] = useState(false);
  const [landedFailed, setLandedFailed] = useState(false);
  const [reduceMotion, setReduceMotion] = useState(false);
  const [progressPct, setProgressPct] = useState(0);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; message: string } | null>(null);
  const [dropY] = useState(() => new Animated.Value(0));
  const elapsedRef = useRef(0);
  const waveStart = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);
  const answerRef = useRef<(optionIdx: number, landed?: boolean) => Promise<void>>(async () => {});

  const current = waves[index];

  useEffect(() => {
    waveStart.current = Date.now();
    AccessibilityInfo.isReduceMotionEnabled().then(setReduceMotion).catch(() => {});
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

  const answer = async (optionIdx: number, landed = false) => {
    if (!current || busyRef.current || paused) return;
    busyRef.current = true;
    setBusy(true);
    setLandedFailed(false);
    const nowMs = Date.now();
    const respMs = Math.max(0, nowMs - (waveStart.current || nowMs));
    try {
      const res = await onAttempt(current.item_id, optionIdx, respMs);
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(
          res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
        ).catch(() => {});
      }
      const nextLives = res.correct ? lives : Math.max(0, lives - 1);
      setLives(nextLives);
      setFeedback(
        landed
          ? { tone: 'error', message: `Hit the baseline! Answer: ${res.expected ?? ''}` }
          : res.correct
            ? { tone: 'success', message: `Caught! +${res.score_delta} pts` }
            : { tone: 'error', message: `Missed. Answer: ${res.expected ?? ''}` },
      );
      const advance = () => {
        pendingAdvanceRef.current = null;
        if (nextLives <= 0 || index + 1 >= waves.length) {
          onAllSolved();
        } else {
          elapsedRef.current = 0;
          dropY.setValue(0);
          waveStart.current = Date.now();
          setProgressPct(0);
          setFeedback(null);
          setIndex((i) => i + 1);
        }
        busyRef.current = false;
        setBusy(false);
      };
      pendingAdvanceRef.current = advance;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 800);
    } catch {
      busyRef.current = false;
      setBusy(false);
      if (landed) setLandedFailed(true);
      setFeedback({ tone: 'error', message: 'Network error — tap an option to continue.' });
    }
  };

  useEffect(() => {
    answerRef.current = answer;
  });

  useEffect(() => {
    if (!current || paused || busy || landedFailed) return;
    const tickMs = 80;
    const id = setInterval(() => {
      elapsedRef.current += tickMs;
      const frac = Math.min(1, elapsedRef.current / current.fall_duration_ms);
      setProgressPct(frac);
      if (!reduceMotion) {
        dropY.setValue(frac * (ARENA_HEIGHT - 54));
      }
      if (frac >= 1) {
        clearInterval(id);
        answerRef.current(-1, true);
      }
    }, tickMs);
    return () => clearInterval(id);
  }, [index, paused, busy, landedFailed, reduceMotion, current, dropY]);

  if (!current) return null;

  return (
    <View style={styles.wrap} testID="game-gravity-challenge">
      <View style={styles.livesRow}>
        <AppText size={12} color={colors.muted}>{`Wave ${index + 1} of ${waves.length}`}</AppText>
        <View style={{ flexDirection: 'row', gap: 4 }}>
          {Array.from({ length: initialLives }).map((_, i) => (
            <Icon key={i} name={i < lives ? 'heart' : 'heart-outline'} size={17} color={i < lives ? colors.error : colors.muted} />
          ))}
        </View>
      </View>

      {/* Falling arena */}
      <View style={styles.arena}>
        {reduceMotion ? (
          <View style={styles.staticPill}>
            <AppText variant="heading" color={colors.onBrand}>{current.headword}</AppText>
            <AppText size={11} color={colors.accent}>{`${Math.max(0, Math.round((1 - progressPct) * current.fall_duration_ms / 1000))}s left`}</AppText>
          </View>
        ) : (
          <Animated.View style={[styles.fallingPill, { transform: [{ translateY: dropY }] }]}>
            <AppText weight="semibold" size={16} color={colors.onBrand}>{current.headword}</AppText>
          </Animated.View>
        )}
        <View style={styles.baseline} />
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      <View style={{ gap: 8 }}>
        {current.options.map((opt, idx) => (
          <Pressable
            key={idx}
            disabled={busy || paused}
            onPress={() => answer(idx)}
            testID={`gravity-option-${idx}`}
            style={styles.optBtn}
          >
            <AppText size={13} style={{ lineHeight: 19 }}>{opt}</AppText>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 12, paddingVertical: t.spacing.md },
  livesRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  arena: {
    height: ARENA_HEIGHT, backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg,
    alignItems: 'center', overflow: 'hidden', justifyContent: 'flex-start', paddingTop: 6,
  },
  fallingPill: {
    backgroundColor: t.colors.brand, paddingHorizontal: 22, paddingVertical: 10,
    borderRadius: 24, borderWidth: 1, borderColor: t.colors.accent,
  },
  staticPill: {
    marginTop: 56, backgroundColor: t.colors.brand, paddingHorizontal: 24, paddingVertical: 14,
    borderRadius: 20, alignItems: 'center', gap: 4, borderWidth: 1, borderColor: t.colors.accent,
  },
  baseline: {
    position: 'absolute', left: 0, right: 0, bottom: 0,
    height: 4, backgroundColor: t.colors.accent,
  },
  optBtn: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.md,
  },
}));
