import React, { useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { playWordPronunciation, type PlaySource, type WordAudio } from '@/src/utils/audio';

const SOURCE_LABEL: Record<Exclude<PlaySource, 'none'>, string> = {
  dictionary: 'Recorded pronunciation',
  generated: 'Generated voice',
  device: "Your device's voice",
};

type Props = { wordId: string; headword: string };

/**
 * Listen button with optional US/UK recordings and a slow replay (recordings are slowed with
 * pitch correction; the device voice speaks more slowly). The source line only appears after
 * audio really started; a failure shows a quiet inline message.
 */
export function PronunciationControls({ wordId, headword }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [audio, setAudio] = useState<WordAudio | null>(null);
  const [loading, setLoading] = useState(false);
  const [source, setSource] = useState<PlaySource | null>(null);

  const [slow, setSlow] = useState(false);

  const play = async (accent?: 'us' | 'uk', slower = false) => {
    if (loading) return;
    setLoading(true);
    setSource(null);
    setSlow(slower);
    try {
      const res = await playWordPronunciation(wordId, headword, accent, audio, slower);
      if (res.audio) setAudio(res.audio);
      setSource(res.source);
    } finally {
      setLoading(false);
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
          accessibilityState={{ busy: loading }}
        >
          {loading ? <ActivityIndicator size="small" color={colors.brand} /> : <Icon name="volume-high" size={20} color={colors.brand} />}
          <AppText variant="label" color={colors.brand}>{loading ? 'Loading…' : 'Listen'}</AppText>
        </Pressable>
        <Pressable testID="pron-slow" onPress={() => play(undefined, true)} style={styles.accent} accessibilityRole="button"
          accessibilityLabel={`Listen to ${headword} slowly`}>
          <AppText variant="label" color={colors.onSurfaceTertiary}>Slow</AppText>
        </Pressable>
        {audio?.us_url ? (
          <Pressable testID="pron-us" onPress={() => play('us')} style={styles.accent} accessibilityRole="button" accessibilityLabel="Play US pronunciation">
            <AppText variant="label" color={colors.onSurfaceTertiary}>US</AppText>
          </Pressable>
        ) : null}
        {audio?.uk_url ? (
          <Pressable testID="pron-uk" onPress={() => play('uk')} style={styles.accent} accessibilityRole="button" accessibilityLabel="Play UK pronunciation">
            <AppText variant="label" color={colors.onSurfaceTertiary}>UK</AppText>
          </Pressable>
        ) : null}
      </View>
      {source === 'none' ? (
        <AppText variant="caption" color={colors.error} style={{ marginTop: 6 }} testID="pron-error" accessibilityLiveRegion="polite">
          Couldn't play audio. Check your sound and try again.
        </AppText>
      ) : source ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }} testID="pron-source">{slow ? `${SOURCE_LABEL[source]}, slowed down` : SOURCE_LABEL[source]}</AppText>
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
