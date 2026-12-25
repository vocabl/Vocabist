import React, { useEffect } from 'react';
import { View } from 'react-native';
import Svg, { Circle } from 'react-native-svg';
import Animated, { Easing, useAnimatedProps, useReducedMotion, useSharedValue, withTiming } from 'react-native-reanimated';
import { useTheme } from '@/src/theme';
import { AppText } from './AppText';

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

type Props = {
  size?: number;
  strokeWidth?: number;
  progress: number; // 0..1
  centerLabel?: string;
  centerSub?: string;
  centerNode?: React.ReactNode;
  color?: string;
  track?: string;
  animated?: boolean;
  accessibilityLabel?: string;
  testID?: string;
};

export function ProgressRing({
  size = 120,
  strokeWidth = 12,
  progress,
  centerLabel,
  centerSub,
  centerNode,
  color,
  track,
  animated = false,
  accessibilityLabel,
  testID,
}: Props) {
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const r = (size - strokeWidth) / 2;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(1, Number.isFinite(progress) ? progress : 0));
  const animatedProgress = useSharedValue(animated && !reducedMotion ? 0 : clamped);

  useEffect(() => {
    if (!animated || reducedMotion) {
      animatedProgress.value = clamped;
      return;
    }
    animatedProgress.value = withTiming(clamped, {
      duration: 600,
      easing: Easing.out(Easing.cubic),
    });
  }, [animated, reducedMotion, clamped, animatedProgress]);

  const animatedProps = useAnimatedProps(() => ({
    strokeDashoffset: c * (1 - animatedProgress.value),
  }));

  const labelFontSize = size <= 84 ? 18 : 24;

  return (
    <View
      testID={testID}
      accessible={!!accessibilityLabel}
      accessibilityRole={accessibilityLabel ? 'progressbar' : undefined}
      accessibilityLabel={accessibilityLabel}
      accessibilityValue={accessibilityLabel ? { min: 0, max: 100, now: Math.round(clamped * 100) } : undefined}
      style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}
    >
      <Svg width={size} height={size}>
        <Circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={track ?? colors.track}
          strokeWidth={strokeWidth}
          fill="none"
        />
        {animated && !reducedMotion ? (
          <AnimatedCircle
            cx={size / 2}
            cy={size / 2}
            r={r}
            stroke={color ?? colors.brand}
            strokeWidth={strokeWidth}
            fill="none"
            strokeDasharray={c}
            animatedProps={animatedProps}
            strokeLinecap="round"
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        ) : (
          <Circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            stroke={color ?? colors.brand}
            strokeWidth={strokeWidth}
            fill="none"
            strokeDasharray={c}
            strokeDashoffset={c * (1 - clamped)}
            strokeLinecap="round"
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        )}
      </Svg>
      {(centerNode || centerLabel || centerSub) && (
        <View style={{ position: 'absolute', alignItems: 'center', justifyContent: 'center', paddingHorizontal: strokeWidth + 4 }}>
          {centerNode ?? (
            <>
              {centerLabel ? (
                <AppText weight="semibold" size={labelFontSize} numberOfLines={1} adjustsFontSizeToFit>
                  {centerLabel}
                </AppText>
              ) : null}
              {centerSub ? <AppText size={11} color={colors.muted} numberOfLines={1}>{centerSub}</AppText> : null}
            </>
          )}
        </View>
      )}
    </View>
  );
}
