import React, { useState } from 'react';
import { LayoutChangeEvent, Platform, Pressable, useWindowDimensions, View } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { IconTile, type Tone } from '../ListRow';

type IconName = React.ComponentProps<typeof Icon>['name'];

export type BentoCardProps = {
  icon: IconName;
  tone?: Tone;
  surface?: 'default' | 'gold' | 'sand';
  eyebrow?: string;
  title: string;
  subtitle?: string;
  metric?: string;
  actionLabel?: string;
  /** Subtle warm background highlight for overdue reviews. */
  emphasized?: boolean;
  onPress?: () => void;
  testID?: string;
  accessibilityHint?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };
/** Minimum available content width required to render two bento cards side-by-side (supports 360dp phones). */
const SIDE_BY_SIDE_MIN_WIDTH = 300;

/**
 * Distinct activity card for Home 3.0's Focus Next section.
 */
export function HomeBentoCard({
  icon,
  tone = 'brand',
  surface = 'default',
  eyebrow,
  title,
  subtitle,
  metric,
  actionLabel,
  emphasized = false,
  onPress,
  testID,
  accessibilityHint,
}: BentoCardProps) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  const cardSurface = emphasized || surface === 'gold'
    ? styles.goldCard
    : surface === 'sand'
    ? styles.sandCard
    : styles.card;
  const warmText = emphasized || surface === 'gold';

  const content = (
    <>
      <View style={styles.cardTop}>
        {surface === 'default' && !emphasized ? (
          <IconTile name={icon} tone={tone} size={36} />
        ) : (
          <Icon
            name={icon}
            size={22}
            color={warmText ? colors.onWarningSoft : colors.brand}
          />
        )}
        {metric ? (
          <AppText
            variant="display"
            color={warmText ? colors.onWarningSoft : colors.onSurface}
            numberOfLines={1}
            style={styles.metric}
          >
            {metric}
          </AppText>
        ) : onPress && !actionLabel ? (
          <Icon name="chevron-right" size={20} color={colors.muted} />
        ) : null}
      </View>
      <View style={styles.cardCopy}>
        {eyebrow ? (
          <AppText
            variant="overline"
            color={warmText ? colors.onWarningSoft : colors.muted}
            numberOfLines={1}
          >
            {eyebrow}
          </AppText>
        ) : null}
        <AppText variant="bodyStrong" color={warmText ? colors.onWarningSoft : colors.onSurface} numberOfLines={3} style={{ marginTop: eyebrow ? 3 : 0 }}>
          {title}
        </AppText>
        {subtitle ? (
          <AppText variant="caption" color={warmText ? colors.onWarningSoft : colors.muted} numberOfLines={2} style={{ marginTop: 3 }}>
            {subtitle}
          </AppText>
        ) : null}
      </View>
      {actionLabel && onPress ? (
        <View style={styles.cardFooter}>
          <AppText variant="label" color={warmText ? colors.onWarningSoft : colors.brand} numberOfLines={1}>
            {actionLabel}
          </AppText>
          <Icon name="chevron-right" size={16} color={warmText ? colors.onWarningSoft : colors.brand} />
        </View>
      ) : null}
    </>
  );

  if (!onPress) {
    return (
      <View
        testID={testID}
        accessible
        accessibilityLabel={[eyebrow, metric, title, subtitle].filter(Boolean).join(', ')}
        style={[styles.base, cardSurface]}
      >
        {content}
      </View>
    );
  }

  const handlePress = () => {
    if (Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    onPress();
  };

  return (
    <Animated.View style={[styles.flexCard, animStyle]}>
      <Pressable
        testID={testID}
        onPress={handlePress}
        onPressIn={() => {
          if (!reducedMotion) scale.set(withSpring(0.975, SPRING_CONFIG));
        }}
        onPressOut={() => {
          if (!reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
        }}
        accessibilityRole="button"
        accessibilityLabel={[eyebrow, metric, title, subtitle].filter(Boolean).join(', ')}
        accessibilityHint={accessibilityHint}
        style={({ pressed }) => [styles.base, cardSurface, styles.flexCard, pressed && styles.pressed]}
      >
        {content}
      </Pressable>
    </Animated.View>
  );
}

type BentoProps = {
  /** Primary reviews card (rendered full-width or side-by-side when sideBySide is true). */
  reviews?: React.ReactNode;
  /** Recommendation card (rendered alongside reviews or full-width). */
  recommendation?: React.ReactNode;
  /** Place cards side-by-side when available width permits (e.g. when reviews are due). */
  sideBySide?: boolean;
  testID?: string;
};

/**
 * Responsive container for Home's Reviews and Recommendation sections.
 * Computes column layout from measured available content width, falling back
 * to window width minus screen padding on first frame.
 */
export function HomeActionBento({ reviews, recommendation, sideBySide = false, testID }: BentoProps) {
  const styles = useStyles();
  const { layout } = useTheme();
  const { width: windowWidth } = useWindowDimensions();
  const fallbackWidth = Math.min(windowWidth, layout.maxContentWidth) - layout.screenPadding * 2;
  const [measuredWidth, setMeasuredWidth] = useState<number | null>(null);

  const availableWidth = measuredWidth ?? fallbackWidth;
  const useTwoColumns = sideBySide && !!reviews && !!recommendation && availableWidth >= SIDE_BY_SIDE_MIN_WIDTH;

  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.round(e.nativeEvent.layout.width);
    if (next > 0 && next !== measuredWidth) setMeasuredWidth(next);
  };

  if (!reviews && !recommendation) return null;

  return (
    <View
      testID={testID}
      onLayout={onLayout}
      style={useTwoColumns ? styles.row : styles.stack}
    >
      {reviews ? <View style={useTwoColumns ? styles.half : undefined}>{reviews}</View> : null}
      {recommendation ? <View style={useTwoColumns ? styles.half : undefined}>{recommendation}</View> : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  row: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: t.spacing.sm,
  },
  stack: {
    gap: t.spacing.md,
  },
  half: {
    flex: 1,
    minWidth: 0,
  },
  flexCard: {
    flexGrow: 1,
  },
  base: {
    borderRadius: t.radius.lg,
    padding: t.spacing.lg,
    gap: t.spacing.sm,
  },
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1,
    borderColor: t.colors.border,
    ...t.shadow.sm,
  },
  goldCard: {
    backgroundColor: t.colors.warningSoft,
  },
  sandCard: {
    backgroundColor: t.colors.surfaceTertiary,
  },
  cardTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: t.spacing.sm,
  },
  metric: {
    flexShrink: 0,
  },
  cardCopy: {
    flexGrow: 1,
    minWidth: 0,
  },
  cardFooter: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: 'auto',
    paddingTop: t.spacing.xs,
  },
  pressed: {
    opacity: 0.9,
  },
}));
