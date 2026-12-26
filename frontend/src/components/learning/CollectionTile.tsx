import React from 'react';
import { Platform, Pressable, StyleProp, View, ViewStyle } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { IconTile } from '../ListRow';
import { Icon } from '../Icon';
import { ProgressBar } from '../ProgressBar';

export type Collection = { slug: string; name: string; icon?: string; word_count: number; description?: string };
export type CollectionSurface = 'default' | 'navy' | 'sand' | 'gold';

type Props = {
  item: Collection;
  onPress: () => void;
  /** Fixed width for horizontal rails; omit in grids and pass `style`. */
  width?: number;
  /** Words the student has practised in this collection (real progress only). */
  practised?: number;
  surface?: CollectionSurface;
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

/** Preview of a vocabulary collection (topic): icon, name, short description, size and progress. */
export function CollectionTile({ item, onPress, width, practised, surface = 'default', style, testID }: Props) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);
  const started = typeof practised === 'number' && practised > 0 && item.word_count > 0;
  const countLine = started
    ? `${Math.min(practised!, item.word_count)} of ${item.word_count} practised`
    : `${item.word_count} ${item.word_count === 1 ? 'word' : 'words'}`;

  const isNavy = surface === 'navy';
  const isGold = surface === 'gold';
  const isSand = surface === 'sand';
  const navySurface = scheme === 'dark' ? colors.surfaceTertiary : colors.brand;
  const navyText = scheme === 'dark' ? colors.onSurface : colors.onBrand;
  const navySub = scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.75)';

  const titleColor = isNavy ? navyText : isGold ? colors.onWarningSoft : colors.onSurface;
  const subColor = isNavy ? navySub : isGold ? colors.onWarningSoft : colors.muted;
  const iconColor = isNavy ? colors.accent : isGold ? colors.onWarningSoft : colors.brand;

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  const handlePress = () => {
    if (Platform.OS !== 'web') Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    onPress();
  };

  return (
    <Animated.View style={[width ? { width } : null, animStyle, style]}>
      <Pressable
        testID={testID}
        onPress={handlePress}
        onPressIn={() => {
          if (!reducedMotion) scale.set(withSpring(0.97, SPRING_CONFIG));
        }}
        onPressOut={() => {
          if (!reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
        }}
        accessibilityRole="button"
        accessibilityLabel={`${item.name}, ${countLine}`}
        style={({ pressed }) => [
          styles.tile,
          isNavy && { backgroundColor: navySurface, borderWidth: 0 },
          isSand && { backgroundColor: colors.surfaceTertiary, borderWidth: 0 },
          isGold && { backgroundColor: colors.warningSoft, borderWidth: 0 },
          pressed && (isNavy ? { opacity: 0.9 } : styles.pressed),
        ]}
      >
        <View style={styles.topRow}>
          {surface === 'default' ? (
            <IconTile name={(item.icon || 'book-open-variant') as React.ComponentProps<typeof Icon>['name']} size={40} />
          ) : (
            <Icon name={(item.icon || 'book-open-variant') as React.ComponentProps<typeof Icon>['name']} size={26} color={iconColor} />
          )}
          <Icon name="chevron-right" size={18} color={subColor} />
        </View>
        <AppText variant="bodyStrong" color={titleColor} numberOfLines={2} style={{ marginTop: 12 }}>
          {item.name}
        </AppText>
        {item.description ? (
          <AppText variant="caption" color={subColor} numberOfLines={2} style={{ marginTop: 2 }}>
            {item.description}
          </AppText>
        ) : null}
        <View style={styles.footer}>
          <AppText variant="overline" color={subColor}>
            {countLine}
          </AppText>
          {started ? (
            <ProgressBar
              value={practised! / item.word_count}
              height={4}
              color={colors.accent}
              trackColor={isNavy ? 'rgba(248,244,234,0.2)' : undefined}
              style={{ marginTop: 6 }}
            />
          ) : null}
        </View>
      </Pressable>
    </Animated.View>
  );
}

const useStyles = makeStyles((t) => ({
  tile: {
    flexGrow: 1,
    minHeight: 152,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  footer: { marginTop: 'auto', paddingTop: 10 },
  pressed: { backgroundColor: t.colors.surfaceTertiary },
}));
