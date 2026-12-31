import React from 'react';
import { View, ViewStyle, Pressable, StyleProp } from 'react-native';
import { makeStyles } from '@/src/theme';

type Props = {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  onPress?: () => void;
  testID?: string;
  padded?: boolean;
  accessibilityLabel?: string;
};

export function Card({ children, style, onPress, testID, padded = true, accessibilityLabel }: Props) {
  const styles = useStyles();
  if (onPress) {
    return (
      <Pressable
        testID={testID}
        onPress={onPress}
        accessibilityRole="button"
        accessibilityLabel={accessibilityLabel}
        style={({ pressed }) => [styles.card, padded && styles.padded, style, pressed && styles.pressed]}
      >
        {children}
      </Pressable>
    );
  }
  return (
    <View testID={testID} accessible={accessibilityLabel ? true : undefined} accessibilityLabel={accessibilityLabel} style={[styles.card, padded && styles.padded, style]}>
      {children}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    borderBottomWidth: 3,
    ...t.shadow.sm,
  },
  padded: { padding: t.spacing.lg },
  pressed: { opacity: 0.94, transform: [{ scale: 0.988 }] },
}));
