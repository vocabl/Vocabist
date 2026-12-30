import React from 'react';
import { Pressable, type PressableProps, type StyleProp, type ViewStyle } from 'react-native';
import Animated, {
  FadeInDown,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
} from 'react-native-reanimated';
import { selectHaptic } from '@/src/utils/feedback';

type RevealProps = {
  children: React.ReactNode;
  step?: number;
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

/** Subtle staggered entrance animation that automatically disables under reduced motion. */
export function RevealBlock({ children, step = 0, style, testID }: RevealProps) {
  const reduced = useReducedMotion();
  return (
    <Animated.View
      entering={reduced ? undefined : FadeInDown.duration(260).delay(Math.min(step, 6) * 45)}
      style={style}
      testID={testID}
    >
      {children}
    </Animated.View>
  );
}

type TactilePressProps = Omit<PressableProps, 'style'> & {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  containerStyle?: StyleProp<ViewStyle>;
  scaleTo?: number;
  haptic?: boolean;
};

/** Interactive surface with crisp spring scale compression and optional light haptics. */
export function TactilePress({
  children,
  style,
  containerStyle,
  scaleTo = 0.975,
  haptic = false,
  onPressIn,
  onPressOut,
  onPress,
  disabled,
  ...rest
}: TactilePressProps) {
  const reduced = useReducedMotion();
  const scale = useSharedValue(1);

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  return (
    <Animated.View style={[containerStyle, animStyle]}>
      <Pressable
        {...rest}
        disabled={disabled}
        onPressIn={(e) => {
          if (!reduced && !disabled) {
            scale.set(withSpring(scaleTo, { damping: 18, stiffness: 320 }));
          }
          onPressIn?.(e);
        }}
        onPressOut={(e) => {
          if (!reduced) {
            scale.set(withSpring(1, { damping: 18, stiffness: 280 }));
          }
          onPressOut?.(e);
        }}
        onPress={(e) => {
          if (haptic && !disabled) selectHaptic();
          onPress?.(e);
        }}
        style={style}
      >
        {children}
      </Pressable>
    </Animated.View>
  );
}
