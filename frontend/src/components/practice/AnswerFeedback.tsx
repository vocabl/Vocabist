import React, { useEffect } from 'react';
import { View } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
import { successHaptic, warnHaptic } from '@/src/utils/feedback';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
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
          borderLeftColor: correct ? colors.success : colors.accent,
          backgroundColor: correct ? colors.successSoft : stage.highlightBg,
        },
      ]}
      testID="answer-feedback"
      accessibilityLiveRegion="polite"
    >
      <View style={styles.head}>
        <Icon name={correct ? 'check-circle' : 'information'} size={22} color={correct ? colors.success : colors.accent} />
        <AppText variant="bodyStrong">{correct ? (justMastered ? 'Correct. You have mastered this word.' : 'Correct') : 'Not quite'}</AppText>
      </View>
      {showAnswerLine ? (
        <AppText variant="body" style={{ marginTop: 8 }}>
          The answer is <AppText variant="body" weight="semibold">{correctAnswer}</AppText>
          {chosen ? <AppText variant="body" color={colors.muted}>{`. You wrote “${chosen}”.`}</AppText> : null}
        </AppText>
      ) : null}
      {note ? <AppText variant="caption" color={colors.onSurfaceTertiary} style={{ marginTop: 8 }}>{note}</AppText> : null}
      <View style={styles.meaning}>
        <AppText variant="label">{q.headword}</AppText>
        {q.explanation ? <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 2, lineHeight: 22 }}>{q.explanation}</AppText> : null}
        {sentence ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 6, lineHeight: 18 }}>
            {highlightWord(sentence, q.headword).map((s, i) =>
              s.match ? <AppText key={i} variant="caption" weight="semibold" color={colors.accent}>{s.text}</AppText> : s.text,
            )}
          </AppText>
        ) : null}
      </View>
      {!correct ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>This word will come back sooner so you can practise it again.</AppText>
      ) : null}
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  box: {
    borderLeftWidth: 5,
    borderRadius: t.radius.lg,
    padding: t.spacing.lg,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  meaning: { marginTop: 12, paddingTop: 10, borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
