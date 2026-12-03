import React, { useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { playWordPronunciation, type WordAudio } from '@/src/utils/audio';

type Props = { wordId: string; headword: string; onUnavailable: () => void };

/**
 * Plays the word (dictionary → generated → device voice). If nothing can play,
 * the student is offered to skip; a listening question is never forced.
 */
export function ListenPrompt({ wordId, headword, onUnavailable }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [audio, setAudio] = useState<WordAudio | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [played, setPlayed] = useState(false);

  const play = async () => {
    if (loading) return;
    setLoading(true);
    setFailed(false);
    try {
      const res = await playWordPronunciation(wordId, headword, undefined, audio);
      if (res.audio) setAudio(res.audio);
      if (res.source === 'none') setFailed(true);
      else setPlayed(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={styles.wrap}>
      <Pressable
        testID="listen-play"
        onPress={play}
        style={({ pressed }) => [styles.play, pressed && { opacity: 0.85 }]}
        accessibilityRole="button"
        accessibilityLabel={played ? 'Play the word again' : 'Play the word'}
        accessibilityState={{ busy: loading }}
      >
        {loading ? <ActivityIndicator color={colors.onBrand} /> : <Icon name="volume-high" size={30} color={colors.onBrand} />}
      </Pressable>
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
        {loading ? 'Loading audio…' : played ? 'Tap to hear it again' : 'Tap to listen'}
      </AppText>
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
