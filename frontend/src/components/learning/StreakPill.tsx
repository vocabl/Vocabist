import React, { useEffect } from 'react';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';

type Props = {
  /** Real streak count from the server. Renders nothing when <= 0. */
  streak: number;
  /** Subtle single pulse when today's goal has just been completed. */
  pulse?: boolean;
  testID?: string;
};

/**
 * Compact gold-tinted streak pill for the editorial Home header.
 * Reads real streak data only and respects reduced-motion preferences.
 */
export function StreakPill({ streak, pulse = false, testID = 'home-streak-pill' }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);

  useEffect(() => {
    if (!pulse || reducedMotion || streak <= 0) return;
    scale.value = withSequence(
      withTiming(1.06, { duration: 180 }),
      withTiming(1, { duration: 220 }),
    );
  }, [pulse, reducedMotion, streak, scale]);

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  if (!Number.isFinite(streak) || streak <= 0) return null;

  const label = streak === 1 ? '1-day streak' : `${streak}-day streak`;

  return (
    <Animated.View
      testID={testID}
      accessible
      accessibilityRole="text"
      accessibilityLabel={label}
      style={[styles.pill, animStyle]}
    >
      <Icon name="fire" size={14} color={colors.accent} />
      <AppText variant="overline" color={colors.onWarningSoft} numberOfLines={1} style={styles.text}>
        {label}
      </AppText>
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  pill: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    gap: t.spacing.xs,
    backgroundColor: t.colors.warningSoft,
    borderRadius: t.radius.pill,
    borderWidth: 1,
    borderColor: t.colors.border,
    paddingHorizontal: 10,
    paddingVertical: 3,
    flexShrink: 1,
  },
  text: {
    letterSpacing: 0.2,
    flexShrink: 1,
  },
}));
