import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import {
  cancelPlayback, currentPlaySeq, playExampleSentence, playWordPronunciation, type WordAudio,
} from '@/src/utils/audio';
import { PLAY_DEADLINE_MS, withDeadline } from '@/src/utils/playback';

type Props = {
  wordId: string; headword: string; onUnavailable: () => void;
  /** listening_sentence: play this stored example sentence (its index in the word's examples) */
  sentence?: string | null; exampleIndex?: number | null;
};

/**
 * Plays the word (dictionary → generated → device voice), or one stored example sentence
 * (generated → device voice), at normal speed or slower. If nothing can play, the student is
 * offered to skip; a listening question is never forced.
 */
export function ListenPrompt({ wordId, headword, onUnavailable, sentence, exampleIndex }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [audio, setAudio] = useState<WordAudio | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [played, setPlayed] = useState(false);

  const aliveRef = useRef(true);
  const playSeqRef = useRef(0);

  const what = sentence ? 'sentence' : 'word';

  // Leaving the question (answered, skipped, or the screen closed): audio still loading for it
  // must not start over the next question, and what is playing stops.
  useEffect(() => {
    aliveRef.current = true;
    return () => {
      aliveRef.current = false;
      cancelPlayback(playSeqRef.current);
    };
  }, []);

  const play = async (slow = false) => {
    if (loading) return;
    setLoading(true);
    setFailed(false);
    try {
      let ok: boolean;
      if (sentence) {
        const pending = playExampleSentence(wordId, sentence, exampleIndex ?? 0, slow);
        playSeqRef.current = currentPlaySeq();
        ok = (await withDeadline(pending, PLAY_DEADLINE_MS, 'none' as const)) !== 'none';
      } else {
        const pending = playWordPronunciation(wordId, headword, undefined, audio, slow);
        playSeqRef.current = currentPlaySeq();
        const res = await withDeadline(pending, PLAY_DEADLINE_MS, { source: 'none' as const, audio: null });
        if (aliveRef.current && res.audio) setAudio(res.audio);
        ok = res.source !== 'none';
      }
      if (!ok) cancelPlayback(playSeqRef.current);        // a stalled request can never start later
      if (!aliveRef.current) return;
      if (!ok) setFailed(true);
      else setPlayed(true);
    } catch {
      // an unexpected player error is shown like unavailable audio (the question can be skipped)
      if (aliveRef.current) setFailed(true);
    } finally {
      if (aliveRef.current) setLoading(false);
    }
  };

  return (
    <View style={styles.wrap}>
      <Pressable
        testID="listen-play"
        onPress={() => play()}
        style={({ pressed }) => [styles.play, pressed && { opacity: 0.85 }]}
        accessibilityRole="button"
        accessibilityLabel={played ? `Play the ${what} again` : `Play the ${what}`}
        accessibilityState={{ busy: loading }}
      >
        {loading ? <ActivityIndicator color={colors.onBrand} /> : <Icon name="volume-high" size={30} color={colors.onBrand} />}
      </Pressable>
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
        {loading ? 'Loading audio…' : played ? 'Tap to hear it again' : 'Tap to listen'}
      </AppText>
      {played && !loading ? (
        <Pressable onPress={() => play(true)} accessibilityRole="button" accessibilityLabel={`Play the ${what} more slowly`}
          hitSlop={8} style={styles.skip} testID="listen-slow">
          <AppText variant="label" color={colors.brand}>Play it slower</AppText>
        </Pressable>
      ) : null}
      {failed ? (
        <View style={styles.failed} accessibilityLiveRegion="polite">
          <AppText variant="caption" color={colors.onErrorSoft} style={{ textAlign: 'center' }}>
            Audio isn't available right now.
          </AppText>
          <Pressable onPress={onUnavailable} accessibilityRole="button" hitSlop={8} style={styles.skip} testID="listen-skip">
            <AppText variant="label" color={colors.brand}>Skip this question</AppText>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { alignItems: 'center', paddingVertical: t.spacing.lg },
  play: { width: 80, height: 80, borderRadius: 40, backgroundColor: t.colors.brand, alignItems: 'center', justifyContent: 'center' },
  failed: { marginTop: t.spacing.md, alignItems: 'center' },
  skip: { minHeight: t.layout.minTouch, justifyContent: 'center' },
}));
