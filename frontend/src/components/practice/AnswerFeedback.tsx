import React from 'react';
import { View } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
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
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const note = !correct && chosen ? q.metadata?.option_notes?.[chosen] : undefined;
  const showAnswerLine = !correct && !(q.options?.length);    // typed answers: show the right spelling
  const sentence = q.metadata?.sentence || q.example || q.card.example;

  return (
    <Animated.View
      entering={reducedMotion ? undefined : FadeInDown.duration(220)}
      style={[
        styles.box,
        { borderColor: correct ? (justMastered ? colors.accent : colors.success) : colors.warning },
      ]}
      testID="answer-feedback"
      accessibilityLiveRegion="polite"
    >
      <View style={styles.head}>
        <Icon
          name={correct ? (justMastered ? 'star-circle' : 'check-circle') : 'information'}
          size={22}
          color={correct ? (justMastered ? colors.accent : colors.success) : colors.warning}
        />
        <AppText variant="bodyStrong" style={{ flex: 1 }}>
          {correct ? (justMastered ? 'Correct. You have mastered this word.' : 'Correct') : 'Not quite'}
        </AppText>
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
              s.match ? <AppText key={i} variant="caption" weight="semibold" color={colors.onSurfaceTertiary}>{s.text}</AppText> : s.text,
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
    borderWidth: 1,
    borderLeftWidth: 4,
    borderRadius: t.radius.md,
    backgroundColor: t.colors.surfaceSecondary,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  meaning: { marginTop: 12, paddingTop: 10, borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
