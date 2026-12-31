import React, { useEffect } from 'react';
import { View } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
import { successHaptic, warnHaptic } from '@/src/utils/feedback';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { RamanMascot } from '../raman/RamanMascot';
import type { Question } from '@/src/utils/practiceSession';
import { highlightWord } from '@/src/utils/highlight';

type Props = {
  question: Question;
  correct: boolean;
  chosen: string | null;
  correctAnswer: string;
  justMastered?: boolean;
};

/** Concise, respectful feedback: result, the right answer, the meaning, and why a choice was wrong. */
export function AnswerFeedback({ question: q, correct, chosen, correctAnswer, justMastered }: Props) {
  const styles = useStyles();
  const { colors, stage } = useTheme();
  const reduced = useReducedMotion();
  useEffect(() => {
    if (correct) successHaptic();
    else warnHaptic();
  }, [correct]);
  const note = !correct && chosen ? q.metadata?.option_notes?.[chosen] : undefined;
  const showAnswerLine = !correct && !(q.options?.length);    // typed answers: show the right spelling
  const sentence = q.metadata?.sentence || q.example || q.card.example;
  return (
    <Animated.View
      entering={reduced ? undefined : FadeInDown.duration(220)}
      style={[
        styles.box,
        {
          backgroundColor: correct ? colors.successSoft : stage.highlightBg,
        },
      ]}
      testID="answer-feedback"
      accessibilityLiveRegion="polite"
    >
      <View style={[styles.bar, { backgroundColor: correct ? colors.success : colors.accent }]} />
      <View style={{ flex: 1 }}>
        <View style={styles.head}>
          <RamanMascot
            size={38}
            state={correct ? (justMastered ? 'achievement' : 'correct') : 'incorrect'}
            testID="feedback-mascot"
          />
          <AppText variant="bodyStrong" color={colors.onSurface} style={{ flex: 1 }}>
            {correct ? (justMastered ? 'Correct · Mastered!' : 'Correct!') : 'Not quite — here is the anchor'}
          </AppText>
          {justMastered ? (
            <View style={[styles.masteredBadge, { backgroundColor: stage.streakBg }]}>
              <Icon name="star" size={12} color={stage.streakInk} />
              <AppText variant="caption" weight="bold" color={stage.streakInk}>Mastered</AppText>
            </View>
          ) : null}
        </View>
        {showAnswerLine ? (
          <AppText variant="body" color={colors.onSurface} style={{ marginTop: 8 }}>
            The answer is <AppText variant="body" weight="semibold" color={colors.onSurface}>{correctAnswer}</AppText>
            {chosen ? <AppText variant="body" color={colors.muted}>{`. You wrote “${chosen}”.`}</AppText> : null}
          </AppText>
        ) : null}
        {note ? <AppText variant="caption" color={colors.onSurfaceTertiary} style={{ marginTop: 8 }}>{note}</AppText> : null}
        <View style={styles.meaning}>
          <AppText variant="label" color={colors.onSurface}>{q.headword}</AppText>
          {q.explanation ? <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 2, lineHeight: 22 }}>{q.explanation}</AppText> : null}
          {sentence ? (
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 6, lineHeight: 19 }}>
              {highlightWord(sentence, q.headword).map((s, i) =>
                s.match ? <AppText key={i} variant="caption" weight="semibold" color={colors.accent}>{s.text}</AppText> : s.text,
              )}
            </AppText>
          ) : null}
        </View>
        {!correct ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
            Scheduled sooner so you get another quick shot at it.
          </AppText>
        ) : null}
      </View>
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  box: {
    flexDirection: 'row',
    gap: t.spacing.md,
    borderRadius: t.radius.lg,
    padding: t.spacing.lg,
  },
  bar: {
    width: 4,
    alignSelf: 'stretch',
    borderRadius: 2,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  masteredBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: t.radius.pill,
  },
  meaning: { marginTop: 12, paddingTop: 10, borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
