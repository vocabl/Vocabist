import React from 'react';
import { Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { selectHaptic } from '@/src/utils/feedback';
import { AppText } from './AppText';

type Props = {
  label: string;
  selected?: boolean;
  onPress?: () => void;
  testID?: string;
  accessibilityLabel?: string;
};

export function Chip({ label, selected, onPress, testID, accessibilityLabel }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      testID={testID}
      onPress={() => {
        if (onPress) {
          selectHaptic();
          onPress();
        }
      }}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ selected: !!selected }}
      hitSlop={{ top: 6, bottom: 6, left: 2, right: 2 }}
      style={({ pressed }) => [styles.chip, selected ? styles.selected : styles.unselected, pressed && !selected && styles.pressed]}
    >
      <AppText
        weight="semibold"
        size={14}
        color={selected ? colors.onBrand : colors.onSurfaceSecondary}
      >
        {label}
      </AppText>
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  chip: {
    height: 38,
    paddingHorizontal: t.spacing.lg,
    borderRadius: t.radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1.5,
    flexShrink: 0,
  },
  selected: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  unselected: { backgroundColor: t.colors.surfaceTertiary, borderColor: 'transparent' },
  pressed: { backgroundColor: t.colors.border },
}));
