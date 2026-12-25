import React from 'react';
import { Platform, Pressable } from 'react-native';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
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
  const handlePress = () => {
    if (Platform.OS !== 'web') Haptics.selectionAsync().catch(() => {});
    onPress?.();
  };
  return (
    <Pressable
      testID={testID}
      onPress={handlePress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ selected: !!selected }}
      hitSlop={{ top: 6, bottom: 6, left: 2, right: 2 }}
      style={({ pressed }) => [styles.chip, selected ? styles.selected : styles.unselected, pressed && !selected && styles.pressed]}
    >
      <AppText
        weight="medium"
        size={14}
        color={selected ? colors.onSurfaceInverse : colors.onSurfaceTertiary}
      >
        {label}
      </AppText>
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  chip: {
    minHeight: 36,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: 6,
    borderRadius: t.radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    flexShrink: 0,
  },
  selected: { backgroundColor: t.colors.surfaceInverse, borderColor: t.colors.surfaceInverse },
  unselected: { backgroundColor: t.colors.surface, borderColor: t.colors.border },
  pressed: { backgroundColor: t.colors.surfaceTertiary },
}));
