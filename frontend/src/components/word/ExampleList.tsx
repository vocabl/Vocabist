import React, { useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { highlightWord } from '@/src/utils/highlight';
import { playExampleSentence, type PlaySource } from '@/src/utils/audio';

type Props = { wordId: string; headword: string; examples: string[] };

type RowState = { loading: boolean; source: PlaySource | null };

/** Stored example sentences with highlighted target vocabulary and editorial left quote bar. */
export function ExampleList({ wordId, headword, examples }: Props) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stage = stageTones[scheme];
  const [state, setState] = useState<Record<number, RowState>>({});

  const play = async (i: number) => {
    if (state[i]?.loading) return;
    setState((s) => ({ ...s, [i]: { loading: true, source: null } }));
    const source = await playExampleSentence(wordId, examples[i], i);
    setState((s) => ({ ...s, [i]: { loading: false, source } }));
  };

  return (
    <View style={{ gap: 12 }}>
      {examples.map((ex, i) => {
        const st = state[i];
        return (
          <View key={`${i}-${ex}`} style={styles.row} testID={`example-${i}`}>
            <View style={{ flex: 1 }}>
              <AppText variant="body" style={styles.sentence}>
                {highlightWord(ex, headword).map((seg, j) =>
                  seg.match ? (
                    <AppText
                      key={j}
                      variant="body"
                      weight="semibold"
                      color={stage.highlightInk}
                      style={[styles.sentence, { backgroundColor: stage.highlightBg }]}
                    >
                      {` ${seg.text} `}
                    </AppText>
                  ) : (
                    seg.text
                  ),
                )}
              </AppText>
              {st?.source === 'none' ? (
                <AppText variant="caption" color={colors.error} style={{ marginTop: 4 }} accessibilityLiveRegion="polite">
                  Couldn't play this sentence. Try again.
                </AppText>
              ) : st?.source === 'device' ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>Read by your device's voice</AppText>
              ) : null}
            </View>
            <Pressable
              testID={i === 0 ? 'example-listen' : `example-listen-${i}`}
              onPress={() => play(i)}
              hitSlop={6}
              style={({ pressed }) => [styles.listen, pressed && { opacity: 0.8 }]}
              accessibilityRole="button"
              accessibilityLabel={`Listen to example ${i + 1}`}
              accessibilityState={{ busy: !!st?.loading }}
            >
              {st?.loading ? <ActivityIndicator size="small" color={colors.brand} /> : <Icon name="volume-high" size={20} color={colors.brand} />}
            </Pressable>
          </View>
        );
      })}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    backgroundColor: t.colors.surfaceTertiary,
    borderTopRightRadius: t.radius.md,
    borderBottomRightRadius: t.radius.md,
    borderTopLeftRadius: 4,
    borderBottomLeftRadius: 4,
    borderLeftWidth: 4,
    borderLeftColor: t.colors.accent,
    padding: t.spacing.md,
  },
  sentence: { lineHeight: 24 },
  listen: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: t.colors.brandTertiary,
    alignItems: 'center',
    justifyContent: 'center',
  },
}));
