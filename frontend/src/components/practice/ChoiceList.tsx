import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { selectHaptic } from '@/src/utils/feedback';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { TactilePress } from '../Motion';

type Props = {
  options: string[];
  selected: string | null;
  onSelect: (o: string) => void;
  /** After the server has checked the answer: highlights right / wrong. */
  reveal?: { correct: string; chosenCorrect: boolean } | null;
  disabled?: boolean;
};

const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F'];

/** Answer options as full-width rows with spring tactile feedback, solid reveal badges, and distractor dimming. */
export function ChoiceList({ options, selected, onSelect, reveal, disabled }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const handleSelect = (option: string) => {
    selectHaptic();
    onSelect(option);
  };
  return (
    <View style={{ gap: 10 }} accessibilityRole="radiogroup">
      {options.map((o, i) => {
        const isSel = selected === o;
        const isAnswer = !!reveal && o.trim().toLowerCase() === reveal.correct.trim().toLowerCase();
        const isWrongPick = !!reveal && isSel && !reveal.chosenCorrect;
        const isDimmed = !!reveal && !isAnswer && !isWrongPick;
        const tone = isAnswer ? 'right' : isWrongPick ? 'wrong' : isSel ? 'selected' : 'idle';
        return (
          <TactilePress
            key={`${i}-${o}`}
            testID={`option-${i}`}
            onPress={() => handleSelect(o)}
            disabled={disabled || !!reveal}
            scaleTo={0.985}
            accessibilityRole="radio"
            accessibilityState={{ selected: isSel, disabled: disabled || !!reveal }}
            accessibilityLabel={`${o}${isAnswer ? ', correct answer' : isWrongPick ? ', your answer, incorrect' : ''}`}
            style={[
              styles.option,
              tone === 'selected' && styles.selected,
              tone === 'right' && styles.right,
              tone === 'wrong' && styles.wrong,
              isDimmed && { opacity: 0.56 },
            ]}
          >
            <View
              style={[
                styles.letter,
                tone === 'selected' && { backgroundColor: colors.brand, borderColor: colors.brand },
                tone === 'right' && { backgroundColor: colors.success, borderColor: colors.success },
                tone === 'wrong' && { backgroundColor: colors.error, borderColor: colors.error },
              ]}
            >
              {tone === 'right' ? (
                <Icon name="check" size={16} color={colors.onBrand} />
              ) : tone === 'wrong' ? (
                <Icon name="close" size={16} color={colors.onBrand} />
              ) : (
                <AppText variant="caption" weight="semibold" color={tone === 'selected' ? colors.onBrand : colors.onSurfaceTertiary}>
                  {LETTERS[i] ?? i + 1}
                </AppText>
              )}
            </View>
            <AppText
              variant="body"
              weight={tone === 'selected' || tone === 'right' ? 'semibold' : 'regular'}
              color={colors.onSurface}
              style={{ flex: 1, lineHeight: 22 }}
            >
              {o}
            </AppText>
          </TactilePress>
        );
      })}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  option: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md,
    minHeight: 58, paddingHorizontal: t.spacing.lg, paddingVertical: t.spacing.md,
    borderRadius: t.radius.lg, borderWidth: 1.5, borderBottomWidth: 3.5,
    borderColor: 'transparent', backgroundColor: t.colors.surfaceTertiary,
  },
  selected: { borderColor: t.colors.brand, borderWidth: 2, borderBottomWidth: 3.5, backgroundColor: t.colors.brandTertiary },
  right: { borderColor: t.colors.success, borderWidth: 2, borderBottomWidth: 3.5, backgroundColor: t.colors.successSoft },
  wrong: { borderColor: t.colors.error, borderWidth: 2, borderBottomWidth: 3.5, backgroundColor: t.colors.errorSoft },
  letter: {
    width: 30, height: 30, borderRadius: 15, borderWidth: 1.5, borderColor: t.colors.borderStrong,
    alignItems: 'center', justifyContent: 'center', backgroundColor: t.colors.surface,
  },
}));
