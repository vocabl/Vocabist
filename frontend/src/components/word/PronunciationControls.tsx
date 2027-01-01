import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import {
  cachedWordAudio, cancelPlayback, currentPlaySeq, playWordPronunciation, prefetchWordAudio, type PlaySource, type WordAudio,
} from '@/src/utils/audio';
import { sourceLine } from '@/src/utils/pronunciation';
import { PLAY_DEADLINE_MS, withDeadline } from '@/src/utils/playback';

type Props = { wordId: string; headword: string };

/**
 * Listen button with optional US/UK recordings and a slow replay (recordings are slowed with
 * pitch correction; the device voice speaks more slowly). Prefetches metadata quietly on mount
 * so tapping Listen starts promptly without stuck spinners or overlapping playback.
 */
export function PronunciationControls({ wordId, headword }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [audio, setAudio] = useState<WordAudio | null>(() => cachedWordAudio(wordId));
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [source, setSource] = useState<PlaySource | null>(null);
  const [slow, setSlow] = useState(false);
  const [played, setPlayed] = useState<'us' | 'uk' | null>(null);
  const [prevWordId, setPrevWordId] = useState(wordId);
  if (prevWordId !== wordId) {
    setPrevWordId(wordId);
    setAudio(cachedWordAudio(wordId));
    setActiveKey(null);
    setSource(null);
    setSlow(false);
    setPlayed(null);
  }
  const aliveRef = useRef(true);
  const reqRef = useRef(0);
  // the shared player's request id for this control's latest tap (stopped when the screen goes)
  const playSeqRef = useRef(0);

  useEffect(() => {
    aliveRef.current = true;
    reqRef.current += 1;
    if (!cachedWordAudio(wordId)) {
      prefetchWordAudio(wordId).then((res) => {
        if (aliveRef.current && res) setAudio(res);
      });
    }
    return () => {
      aliveRef.current = false;
      // leaving the word: a lookup still in flight must not start playing on the next screen
      cancelPlayback(playSeqRef.current);
    };
  }, [wordId]);

  const play = async (accent?: 'us' | 'uk', slower = false) => {
    const key = slower ? 'slow' : (accent ?? 'listen');
    if (activeKey === key) return;
    const myReq = ++reqRef.current;
    setActiveKey(key);
    setSource(null);
    setSlow(slower);
    try {
      const pending = playWordPronunciation(wordId, headword, accent, audio ?? cachedWordAudio(wordId), slower);
      playSeqRef.current = currentPlaySeq();
      const mySeq = playSeqRef.current;
      // every tap settles: a request that never settles is cancelled and shown as unavailable
      const res = await withDeadline(pending, PLAY_DEADLINE_MS, { source: 'none' as PlaySource, audio: null });
      if (res.source === 'none') cancelPlayback(mySeq);   // a stalled request can never start later
      if (!aliveRef.current || reqRef.current !== myReq) return;
      if (res.audio) setAudio(res.audio);
      setPlayed(res.played ?? null);
      setSource(res.source);
    } catch {
      if (aliveRef.current && reqRef.current === myReq) setSource('none');
    } finally {
      if (aliveRef.current && reqRef.current === myReq) setActiveKey(null);
    }
  };

  return (
    <View>
      <View style={styles.row}>
        <Pressable
          testID="pron-listen"
          onPress={() => play()}
          style={({ pressed }) => [styles.listen, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel={`Listen to the pronunciation of ${headword}`}
          accessibilityState={{ busy: activeKey === 'listen' }}
        >
          {activeKey === 'listen' ? <ActivityIndicator size="small" color={colors.brand} /> : <Icon name="volume-high" size={20} color={colors.brand} />}
          <AppText variant="label" color={colors.brand}>{activeKey === 'listen' ? 'Loading…' : 'Listen'}</AppText>
        </Pressable>
        <Pressable
          testID="pron-slow"
          onPress={() => play(undefined, true)}
          style={({ pressed }) => [styles.accent, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel={`Listen to ${headword} slowly`}
          accessibilityState={{ busy: activeKey === 'slow' }}
        >
          {activeKey === 'slow' ? <ActivityIndicator size="small" color={colors.brand} /> : <AppText variant="label" color={colors.onSurfaceTertiary}>Slow</AppText>}
        </Pressable>
        {audio?.us_url ? (
          <Pressable
            testID="pron-us"
            onPress={() => play('us')}
            style={({ pressed }) => [styles.accent, pressed && styles.pressed]}
            accessibilityRole="button"
            accessibilityLabel="Play US pronunciation"
            accessibilityState={{ busy: activeKey === 'us' }}
          >
            {activeKey === 'us' ? <ActivityIndicator size="small" color={colors.brand} /> : <AppText variant="label" color={colors.onSurfaceTertiary}>US</AppText>}
          </Pressable>
        ) : null}
        {audio?.uk_url ? (
          <Pressable
            testID="pron-uk"
            onPress={() => play('uk')}
            style={({ pressed }) => [styles.accent, pressed && styles.pressed]}
            accessibilityRole="button"
            accessibilityLabel="Play UK pronunciation"
            accessibilityState={{ busy: activeKey === 'uk' }}
          >
            {activeKey === 'uk' ? <ActivityIndicator size="small" color={colors.brand} /> : <AppText variant="label" color={colors.onSurfaceTertiary}>UK</AppText>}
          </Pressable>
        ) : null}
      </View>
      {source === 'none' ? (
        <AppText variant="caption" color={colors.error} style={{ marginTop: 6 }} testID="pron-error" accessibilityLiveRegion="polite">
          Couldn't play audio. Check your sound and try again.
        </AppText>
      ) : source ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }} testID="pron-source">{sourceLine(source, played, slow)}</AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  listen: {
    flexDirection: 'row', alignItems: 'center', gap: 6, height: t.layout.minTouch, paddingHorizontal: t.spacing.lg,
    borderRadius: t.radius.pill, backgroundColor: t.colors.brandTertiary,
  },
  accent: {
    minWidth: t.layout.minTouch, height: t.layout.minTouch, borderRadius: t.layout.minTouch / 2, borderWidth: 1,
    borderColor: t.colors.border, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 10,
  },
  pressed: { opacity: 0.8 },
}));
