import React from 'react';
import { Platform, View, ViewStyle, Pressable, StyleProp } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles } from '@/src/theme';

type Props = {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  onPress?: () => void;
  testID?: string;
  padded?: boolean;
  accessibilityLabel?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

export function Card({ children, style, onPress, testID, padded = true, accessibilityLabel }: Props) {
  const styles = useStyles();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  if (onPress) {
    const handlePress = () => {
      if (Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
      onPress();
    };
    return (
      <Animated.View style={animStyle}>
        <Pressable
          testID={testID}
          onPress={handlePress}
          onPressIn={() => {
            if (!reducedMotion) scale.set(withSpring(0.985, SPRING_CONFIG));
          }}
          onPressOut={() => {
            if (!reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
          }}
          accessibilityRole="button"
          accessibilityLabel={accessibilityLabel}
          style={({ pressed }) => [styles.card, padded && styles.padded, style, pressed && styles.pressed]}
        >
          {children}
        </Pressable>
      </Animated.View>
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
    borderWidth: 1,
    borderColor: t.colors.border,
    ...t.shadow.sm,
  },
  padded: { padding: t.spacing.lg },
  pressed: { opacity: 0.92 },
}));
