import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, View } from 'react-native';
import { Image } from 'expo-image';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { getGuessImageAsset } from '@/src/utils/guessImageAssets';
import type { AttemptResult } from '@/src/utils/games';

export type GuessImageCard = {
  item_id: string;
  word_id: string;
  image_asset_id?: string | null;
  image_url: string | null;
  image_status: 'verified_asset' | 'unavailable_fallback';
  image_attribution?: string | null;
  image_licence?: string | null;
  visual_cue_icon: string;
  contextual_clue: string;
  part_of_speech: string;
  options: string[];
  hint: string;
};

type Props = {
  cards: GuessImageCard[];
  paused: boolean;
  onAttempt: (itemId: string, answer: number, responseMs: number) => Promise<AttemptResult>;
  onHint?: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
};

const _nowMs = () => Date.now();

export function GuessTheImageGame({ cards, paused, onAttempt, onHint, onAllSolved }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [idx, setIdx] = useState(0);
  const [busy, setBusy] = useState(false);
  const [hintText, setHintText] = useState<string | null>(null);
  const [imgFailed, setImgFailed] = useState(false);
  const [imgLoading, setImgLoading] = useState(false);
  const [retryKey, setRetryKey] = useState(0);
  const [feedback, setFeedback] = useState<{ ok: boolean; expected?: string; error?: string } | null>(null);
  const startRef = useRef(0);
  const busyRef = useRef(false);
  const nextTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAdvanceRef = useRef<(() => void) | null>(null);
  const current = cards[idx];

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

  const choose = async (optIdx: number) => {
    if (busyRef.current || paused || feedback) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const now = _nowMs();
      const elapsed = startRef.current ? Math.max(0, now - startRef.current) : 0;
      const res = await onAttempt(current.item_id, optIdx, elapsed);
      setFeedback({ ok: res.correct, expected: res.expected ? String(res.expected) : undefined });
      const advance = () => {
        pendingAdvanceRef.current = null;
        setFeedback(null);
        busyRef.current = false;
        setBusy(false);
        if (idx + 1 >= cards.length) onAllSolved();
        else {
          setHintText(null);
          setImgFailed(false);
          setImgLoading(false);
          setIdx((n) => n + 1);
        }
      };
      pendingAdvanceRef.current = advance;
      nextTimer.current = setTimeout(() => {
        nextTimer.current = null;
        advance();
      }, 900);
    } catch {
      busyRef.current = false;
      setBusy(false);
      setFeedback({ ok: false, error: 'Network error — please tap an option to retry.' });
    }
  };

  const askHint = async () => {
    if (paused || busyRef.current || hintText) return;
    if (onHint) {
      busyRef.current = true;
      setBusy(true);
      try {
        const text = await onHint(current.item_id);
        setHintText(text || current.hint);
      } catch {
        setHintText(current.hint);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    } else {
      setHintText(current.hint);
    }
  };

  const localAsset = getGuessImageAsset(current.image_asset_id);
  const hasRemote = Boolean(current.image_url && current.image_url.startsWith('https://'));
  const showRealImage =
    current.image_status === 'verified_asset'
    && Boolean(localAsset || hasRemote)
    && !imgFailed;

  const imageSource = localAsset ?? (hasRemote ? { uri: current.image_url! } : null);

  return (
    <View style={styles.wrap} testID="guess-image-game">
      <View style={styles.card}>
        <View style={styles.visualBox}>
          {showRealImage && imageSource ? (
            <View style={styles.imageWrap}>
              <Image
                key={`${current.item_id}-${retryKey}`}
                source={imageSource}
                style={styles.image}
                contentFit="cover"
                cachePolicy="memory-disk"
                transition={180}
                onLoadStart={() => setImgLoading(true)}
                onLoad={() => setImgLoading(false)}
                onError={() => {
                  setImgLoading(false);
                  setImgFailed(true);
                }}
                accessibilityLabel={`Vocabulary illustration for card ${idx + 1}`}
              />
              {imgLoading ? (
                <View style={styles.loadingOverlay}>
                  <ActivityIndicator size="small" color={colors.brand} />
                </View>
              ) : null}
            </View>
          ) : (
            <View style={styles.fallback}>
              <Icon name="image-off-outline" size={32} color={colors.muted} />
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 6, textAlign: 'center' }}>
                {imgFailed
                  ? 'Image could not be loaded — use the contextual clue below.'
                  : 'No verified image asset yet — use the contextual clue below.'}
              </AppText>
              {imgFailed && hasRemote ? (
                <Pressable
                  onPress={() => {
                    setImgFailed(false);
                    setRetryKey((k) => k + 1);
                  }}
                  style={{ marginTop: 8 }}
                  accessibilityRole="button"
                  accessibilityLabel="Retry loading image"
                  testID="guess-image-retry"
                >
                  <AppText variant="caption" color={colors.brand}>Retry image</AppText>
                </Pressable>
              ) : null}
            </View>
          )}
        </View>
        {showRealImage && current.image_attribution ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 4, fontSize: 10 }}>
            {current.image_attribution}
          </AppText>
        ) : null}
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }}>
          {`${current.part_of_speech ? `${current.part_of_speech} · ` : ''}Card ${idx + 1} / ${cards.length}`}
        </AppText>
        <AppText variant="bodyStrong" style={{ marginTop: 6 }}>{current.contextual_clue}</AppText>
        {hintText ? (
          <AppText variant="caption" color={colors.brand} style={{ marginTop: 6 }}>{hintText}</AppText>
        ) : (
          <Pressable
            onPress={askHint}
            disabled={paused || busy}
            style={{ marginTop: 8 }}
            accessibilityRole="button"
            accessibilityLabel="Show hint"
            testID="guess-image-hint"
          >
            <AppText variant="caption" color={colors.brand}>Show hint</AppText>
          </Pressable>
        )}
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
        <AppText variant="caption" color={feedback.ok ? colors.success : colors.error} accessibilityLiveRegion="polite">
          {feedback.error ? feedback.error : feedback.ok ? 'Correct!' : `Answer: ${feedback.expected ?? ''}`}
        </AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 14, paddingTop: 12 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  visualBox: { borderRadius: t.radius.md, overflow: 'hidden', borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface },
  imageWrap: { position: 'relative', width: '100%', height: 220, backgroundColor: t.colors.surface },
  image: { width: '100%', height: 220 },
  loadingOverlay: { position: 'absolute', inset: 0, alignItems: 'center', justifyContent: 'center', backgroundColor: t.colors.surface },
  fallback: { height: 120, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16 },
  option: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: 14 },
}));
