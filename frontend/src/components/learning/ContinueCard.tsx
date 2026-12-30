import React from 'react';
import { Platform, Pressable, View } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { IconTile, type Tone } from '../ListRow';
import { ProgressBar } from '../ProgressBar';

type IconName = React.ComponentProps<typeof Icon>['name'];

type Props = {
  icon: IconName;
  tone?: Tone;
  eyebrow?: string;
  title: string;
  subtitle?: string;
  /** Optional real progress (shown only when total > 0). */
  progress?: { done: number; total: number } | null;
  actionLabel?: string;
  onPress: () => void;
  testID?: string;
  accessibilityHint?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

/**
 * Spotlight continuation card for Home 2.0 (unfinished session, active path step,
 * or last studied word). Uses a left accent bar and optional progress bar so it
 * stands apart from standard navigation rows.
 */
export function ContinueCard({
  icon,
  tone = 'brand',
  eyebrow,
  title,
  subtitle,
  progress,
  actionLabel,
  onPress,
  testID,
  accessibilityHint,
}: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);

  const hasProgress = !!progress && progress.total > 0 && Number.isFinite(progress.done);
  const ratio = hasProgress ? Math.max(0, Math.min(1, progress!.done / progress!.total)) : 0;
  const pct = Math.round(ratio * 100);
  const stripeColor = tone === 'accent' || tone === 'warning' ? colors.accent : colors.brand;

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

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
          if (!reducedMotion) scale.set(withSpring(0.98, SPRING_CONFIG));
        }}
        onPressOut={() => {
          if (!reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
        }}
        accessibilityRole="button"
        accessibilityLabel={[eyebrow, title, subtitle, hasProgress ? `${pct}% complete` : null].filter(Boolean).join(', ')}
        accessibilityHint={accessibilityHint}
        style={({ pressed }) => [styles.card, pressed && styles.pressed]}
      >
        <View style={[styles.stripe, { backgroundColor: stripeColor }]} />
        <View style={styles.body}>
          <View style={styles.topRow}>
            <IconTile name={icon} tone={tone} size={44} />
            <View style={styles.copy}>
              {eyebrow ? (
                <AppText variant="overline" color={tone === 'accent' ? colors.onWarningSoft : colors.brand} numberOfLines={1}>
                  {eyebrow}
                </AppText>
              ) : null}
              <AppText variant="bodyStrong" numberOfLines={2} style={{ marginTop: eyebrow ? 1 : 0 }}>
                {title}
              </AppText>
              {subtitle ? (
                <AppText variant="caption" color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>
                  {subtitle}
                </AppText>
              ) : null}
            </View>
            <View style={styles.trailing}>
              {actionLabel ? (
                <View style={styles.actionPill}>
                  <AppText variant="overline" color={colors.brand} numberOfLines={1}>
                    {actionLabel}
                  </AppText>
                  <Icon name="chevron-right" size={16} color={colors.brand} />
                </View>
              ) : (
                <Icon name="chevron-right" size={22} color={colors.muted} />
              )}
            </View>
          </View>
          {hasProgress ? (
            <View style={styles.progressRow}>
              <ProgressBar
                value={ratio}
                height={5}
                color={stripeColor}
                style={{ flex: 1 }}
                accessibilityLabel={`${pct}% complete`}
              />
              <AppText variant="overline" color={colors.muted}>{pct}%</AppText>
            </View>
          ) : null}
        </View>
      </Pressable>
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    flexDirection: 'row',
    overflow: 'hidden',
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderBottomWidth: 3,
    borderColor: t.colors.border,
    ...t.shadow.sm,
  },
  stripe: {
    width: 5,
  },
  body: {
    flex: 1,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md + 2,
    gap: t.spacing.md,
  },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
  },
  copy: {
    flex: 1,
    minWidth: 0,
  },
  trailing: {
    justifyContent: 'center',
    alignItems: 'flex-end',
    flexShrink: 0,
  },
  actionPill: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: t.colors.brandTertiary,
    borderRadius: t.radius.pill,
    paddingLeft: 10,
    paddingRight: 4,
    paddingVertical: 4,
  },
  progressRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
  },
  pressed: {
    backgroundColor: t.colors.surfaceTertiary,
  },
}));
