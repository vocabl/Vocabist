import React from 'react';
import { Pressable, ActivityIndicator, View, ViewStyle, Platform } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';

type Variant = 'primary' | 'secondary' | 'accent' | 'ghost' | 'danger' | 'inverse';

type Props = {
  label: string;
  onPress?: () => void;
  variant?: Variant;
  loading?: boolean;
  /** Optional text shown next to the spinner while loading. */
  loadingLabel?: string;
  disabled?: boolean;
  icon?: React.ComponentProps<typeof Icon>['name'];
  style?: ViewStyle;
  testID?: string;
  size?: 'md' | 'lg';
  haptic?: boolean;
  /** Screen-reader label; defaults to the visible label. */
  accessibilityLabel?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

export function Button({
  label, onPress, variant = 'primary', loading, loadingLabel, disabled, icon, style, testID, size = 'lg', haptic = true, accessibilityLabel,
}: Props) {
  const styles = useStyles();
  const theme = useTheme();
  const { colors, scheme } = theme;
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);
  const isDisabled = disabled || loading;
  const mutedDisabled = !!disabled && !loading;

  const bg: Record<Variant, string> = {
    primary: mutedDisabled ? colors.surfaceTertiary : colors.brand,
    secondary: mutedDisabled ? colors.surfaceTertiary : colors.brandTertiary,
    accent: mutedDisabled ? colors.surfaceTertiary : colors.accent,
    ghost: 'transparent',
    danger: mutedDisabled ? colors.surfaceTertiary : colors.error,
    inverse: mutedDisabled ? colors.surfaceTertiary : '#FFFFFF',
  };
  const fg: Record<Variant, string> = {
    primary: mutedDisabled ? colors.muted : colors.onBrand,
    secondary: mutedDisabled ? colors.muted : colors.onBrandTertiary,
    accent: mutedDisabled ? colors.muted : colors.onAccent,
    ghost: mutedDisabled ? colors.muted : colors.brand,
    danger: mutedDisabled ? colors.muted : colors.onError,
    inverse: mutedDisabled ? colors.muted : '#0B4D50',
  };
  const lipColor =
    variant === 'primary'
      ? (scheme === 'dark' ? '#279B91' : '#08484A')
      : variant === 'accent'
        ? (scheme === 'dark' ? '#C75824' : '#8F2D04')
        : variant === 'danger'
          ? (scheme === 'dark' ? '#CC465B' : '#96152B')
          : variant === 'inverse'
            ? '#B5DCD8'
            : colors.borderStrong;

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  const handlePressIn = () => {
    if (isDisabled || reducedMotion) return;
    scale.set(withSpring(0.975, SPRING_CONFIG));
  };

  const handlePressOut = () => {
    if (reducedMotion) return;
    scale.set(withSpring(1, SPRING_CONFIG));
  };

  const handlePress = () => {
    if (isDisabled) return;
    if (haptic && Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    onPress?.();
  };

  const hasTactileLip = !mutedDisabled && (variant === 'primary' || variant === 'accent' || variant === 'danger' || variant === 'secondary' || variant === 'inverse');

  return (
    <Animated.View style={[animStyle, style]}>
      <Pressable
        testID={testID}
        onPress={handlePress}
        onPressIn={handlePressIn}
        onPressOut={handlePressOut}
        disabled={isDisabled}
        accessibilityRole="button"
        accessibilityLabel={accessibilityLabel ?? label}
        accessibilityState={{ disabled: !!isDisabled, busy: !!loading }}
        style={({ pressed }) => [
          styles.base,
          size === 'md' && styles.md,
          { backgroundColor: bg[variant] },
          hasTactileLip && !pressed && { borderBottomWidth: 3.5, borderBottomColor: lipColor },
          variant === 'secondary' && !mutedDisabled && { borderWidth: 1, borderColor: colors.brandSecondary, borderBottomWidth: pressed ? 1 : 3, borderBottomColor: colors.borderStrong },
          (variant === 'primary' || variant === 'accent' || variant === 'inverse') && !mutedDisabled && styles.elevated,
          variant === 'ghost' && styles.ghostBorder,
          mutedDisabled && variant !== 'ghost' && styles.disabledBorder,
          pressed && !isDisabled && styles.pressed,
          mutedDisabled && variant === 'ghost' && styles.disabledGhost,
        ]}
      >
        {loading ? (
          loadingLabel ? (
            <View style={styles.row}>
              <ActivityIndicator color={fg[variant]} size="small" />
              <AppText weight="semibold" size={16} color={fg[variant]} style={styles.label}>
                {loadingLabel}
              </AppText>
            </View>
          ) : (
            <ActivityIndicator color={fg[variant]} />
          )
        ) : (
          <View style={styles.row}>
            {icon ? <Icon name={icon} size={20} color={fg[variant]} /> : null}
            <AppText weight="semibold" size={16} color={fg[variant]} style={styles.label}>
              {label}
            </AppText>
          </View>
        )}
      </Pressable>
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  base: {
    minHeight: 56,
    borderRadius: t.radius.md,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: t.spacing.xl,
    paddingVertical: t.spacing.sm,
    flexDirection: 'row',
  },
  md: { minHeight: 46, borderRadius: t.radius.sm, paddingHorizontal: t.spacing.lg, paddingVertical: 6 },
  elevated: Platform.OS === 'android' ? {} : t.shadow.sm,
  ghostBorder: { borderWidth: 1.5, borderColor: t.colors.borderStrong, backgroundColor: t.colors.surfaceSecondary },
  disabledBorder: { borderWidth: 1, borderColor: t.colors.border },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: t.spacing.sm },
  label: { textAlign: 'center', flexShrink: 1, letterSpacing: 0.1 },
  pressed: { opacity: 0.92, transform: [{ translateY: 1 }] },
  disabledGhost: { opacity: 0.6 },
}));
