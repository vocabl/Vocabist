import React, { useEffect } from 'react';
import { View, StyleProp, ViewStyle } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useReducedMotion, useSharedValue, withTiming } from 'react-native-reanimated';
import { useTheme } from '@/src/theme';

type Props = {
  /** 0..1 */
  value: number;
  height?: number;
  color?: string;
  trackColor?: string;
  accessibilityLabel?: string;
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

/** Smooth linear progress indicator respecting reduced-motion preferences. */
export function ProgressBar({ value, height = 8, color, trackColor, accessibilityLabel, style, testID }: Props) {
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const pct = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  const progress = useSharedValue(pct);

  useEffect(() => {
    if (reducedMotion) {
      progress.set(pct);
      return;
    }
    progress.set(withTiming(pct, { duration: 360, easing: Easing.out(Easing.cubic) }));
  }, [pct, reducedMotion, progress]);

  const fillStyle = useAnimatedStyle(() => ({
    width: `${progress.value * 100}%`,
  }));

  return (
    <View
      testID={testID}
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={accessibilityLabel}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(pct * 100) }}
      style={[{ height, borderRadius: height / 2, backgroundColor: trackColor ?? colors.track, overflow: 'hidden' }, style]}
    >
      <Animated.View
        style={[
          { height: '100%', borderRadius: height / 2, backgroundColor: color ?? colors.brand },
          fillStyle,
        ]}
      />
    </View>
  );
}
