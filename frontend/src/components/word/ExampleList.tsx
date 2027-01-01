import React, { useEffect, useMemo, useRef, useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { highlightWord } from '@/src/utils/highlight';
import { playExampleSentence, stopAudio, type PlaySource } from '@/src/utils/audio';
import { selectHaptic } from '@/src/utils/feedback';

type Props = { wordId: string; headword: string; examples: string[] };

type RowState = { loading: boolean; source: PlaySource | null };

/** Stored example sentences with highlighted target vocabulary, optional cloze practice, and editorial Coral bar. */
export function ExampleList({ wordId, headword, examples }: Props) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stage = stageTones[scheme];
  const [state, setState] = useState<Record<number, RowState>>({});
  const [clozeMode, setClozeMode] = useState(false);
  const [revealed, setRevealed] = useState<Record<number, boolean>>({});
  const [prevWordId, setPrevWordId] = useState(wordId);
  if (prevWordId !== wordId) {
    setPrevWordId(wordId);
    setState({});
    setRevealed({});
  }
  const aliveRef = useRef(true);
  const reqRef = useRef(0);

  useEffect(() => {
    aliveRef.current = true;
    reqRef.current += 1;
    return () => {
      aliveRef.current = false;
      stopAudio();
    };
  }, [wordId]);

  const hasMatchableWord = useMemo(
    () => examples.some((ex) => highlightWord(ex, headword).some((seg) => seg.match)),
    [examples, headword],
  );

  const toggleCloze = () => {
    selectHaptic();
    setClozeMode((prev) => {
      if (prev) setRevealed({});
      return !prev;
    });
  };

  const toggleRevealSentence = (i: number) => {
    if (!clozeMode) return;
    selectHaptic();
    setRevealed((prev) => ({ ...prev, [i]: !prev[i] }));
  };

  const play = async (i: number) => {
    if (state[i]?.loading) return;
    const myReq = ++reqRef.current;
    setState((s) => ({ ...s, [i]: { loading: true, source: null } }));
    const source = await playExampleSentence(wordId, examples[i], i);
    if (!aliveRef.current || reqRef.current !== myReq) return;
    setState((s) => ({ ...s, [i]: { loading: false, source } }));
  };

  return (
    <View style={{ gap: 12 }}>
      {hasMatchableWord ? (
        <View style={styles.toolbar}>
          <Pressable
            testID="examples-cloze-toggle"
            onPress={toggleCloze}
            accessibilityRole="button"
            accessibilityLabel={clozeMode ? 'Show target word in all examples' : 'Hide target word in examples to practise in context'}
            style={({ pressed }) => [
              styles.clozeChip,
              { backgroundColor: clozeMode ? stage.highlightBg : colors.brandTertiary },
              pressed && { opacity: 0.8 },
            ]}
          >
            <Icon name={clozeMode ? 'eye-outline' : 'pencil-outline'} size={14} color={clozeMode ? stage.highlightInk : colors.brand} />
            <AppText variant="caption" weight="semibold" color={clozeMode ? stage.highlightInk : colors.brand}>
              {clozeMode ? 'Cloze active · tap sentence to peek' : 'Practise in context'}
            </AppText>
          </Pressable>
        </View>
      ) : null}

      {examples.map((ex, i) => {
        const st = state[i];
        const segments = highlightWord(ex, headword);
        const canHide = clozeMode && segments.some((s) => s.match);
        const isBlanked = canHide && !revealed[i];
        return (
          <View key={`${i}-${ex}`} style={styles.row} testID={`example-${i}`}>
            <View style={[styles.bar, { backgroundColor: colors.accent }]} />
            <Pressable
              style={{ flex: 1 }}
              disabled={!canHide}
              onPress={() => toggleRevealSentence(i)}
              testID={canHide ? `example-cloze-${i}` : undefined}
              accessibilityRole={canHide ? 'button' : 'text'}
              accessibilityHint={canHide ? (isBlanked ? 'Tap to reveal hidden word' : 'Tap to hide word again') : undefined}
            >
              <AppText variant="body" style={styles.sentence}>
                {segments.map((seg, j) =>
                  seg.match ? (
                    <AppText
                      key={j}
                      variant="body"
                      weight="semibold"
                      color={stage.highlightInk}
                      style={[
                        styles.sentence,
                        { backgroundColor: stage.highlightBg },
                      ]}
                    >
                      {isBlanked ? '  ______  ' : ` ${seg.text} `}
                    </AppText>
                  ) : (
                    seg.text
                  ),
                )}
              </AppText>
              {canHide ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>
                  {isBlanked ? 'Tap sentence to reveal word' : 'Tap again to hide'}
                </AppText>
              ) : null}
              {st?.source === 'none' ? (
                <AppText variant="caption" color={colors.error} style={{ marginTop: 4 }} accessibilityLiveRegion="polite">
                  Couldn't play this sentence. Try again.
                </AppText>
              ) : st?.source === 'device' ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>Read by your device's voice</AppText>
              ) : null}
            </Pressable>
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
  toolbar: { flexDirection: 'row', justifyContent: 'flex-start' },
  clozeChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: t.radius.pill,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.md,
    padding: t.spacing.md,
  },
  bar: {
    width: 3.5,
    alignSelf: 'stretch',
    borderRadius: 2,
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
