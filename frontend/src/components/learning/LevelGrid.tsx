import React from 'react';
import { Platform, View, Pressable } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSpring } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';

/** `word_count` is null when counts could not be loaded (the card still opens the list). */
export type LevelInfo = { cefr: string; name: string; word_count: number | null; is_student_level?: boolean };

type Props = {
  levels: LevelInfo[];
  selected?: string;
  onSelect: (cefr: string) => void;
  testID?: string;
};

const SPRING_CONFIG = { damping: 18, stiffness: 320, mass: 0.6 };

function LevelCard({
  item: l,
  isSel,
  onSelect,
}: {
  item: LevelInfo;
  isSel: boolean;
  onSelect: (cefr: string) => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const scale = useSharedValue(1);
  const empty = l.word_count === 0;

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
  }));

  const handlePress = () => {
    if (Platform.OS !== 'web') Haptics.selectionAsync().catch(() => {});
    onSelect(l.cefr);
  };

  return (
    <Animated.View style={[styles.cardWrap, animStyle]}>
      <Pressable
        testID={`level-card-${l.cefr}`}
        onPress={handlePress}
        onPressIn={() => {
          if (!empty && !reducedMotion) scale.set(withSpring(0.965, SPRING_CONFIG));
        }}
        onPressOut={() => {
          if (!empty && !reducedMotion) scale.set(withSpring(1, SPRING_CONFIG));
        }}
        disabled={empty}
        accessibilityRole="button"
        accessibilityState={{ selected: isSel, disabled: empty }}
        accessibilityLabel={`${l.cefr}, ${l.name}${l.word_count == null ? '' : `, ${l.word_count} words`}${l.is_student_level ? ', your level' : ''}`}
        style={({ pressed }) => [
          styles.card,
          isSel && styles.selected,
          l.is_student_level && !isSel && styles.mineCard,
          empty && styles.empty,
          pressed && !isSel && styles.pressed,
        ]}
      >
        <View style={styles.top}>
          <AppText variant="heading" color={isSel ? colors.onBrand : colors.onSurface}>{l.cefr}</AppText>
          {l.is_student_level ? (
            <View style={[styles.mine, isSel && { backgroundColor: colors.accent }]}>
              <AppText size={10} weight="semibold" color={isSel ? colors.onAccent : colors.onWarningSoft}>YOU</AppText>
            </View>
          ) : null}
        </View>
        <AppText variant="caption" numberOfLines={2} color={isSel ? colors.onBrand : colors.onSurfaceTertiary} style={{ marginTop: 2 }}>
          {l.name}
        </AppText>
        <AppText variant="overline" color={isSel ? colors.onBrand : colors.muted} style={{ marginTop: 'auto', paddingTop: 8 }}>
          {l.word_count == null ? 'Browse words' : empty ? 'Coming soon' : `${l.word_count} words`}
        </AppText>
      </Pressable>
    </Animated.View>
  );
}

/** Six CEFR level cards in a 3-column grid with real published word counts. */
export function LevelGrid({ levels, selected, onSelect, testID }: Props) {
  const styles = useStyles();
  return (
    <View style={styles.grid} testID={testID}>
      {levels.map((l) => (
        <LevelCard key={l.cefr} item={l} isSel={selected === l.cefr} onSelect={onSelect} />
      ))}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  cardWrap: {
    flexBasis: '31%',
    flexGrow: 1,
    minWidth: 96,
  },
  card: {
    flexGrow: 1,
    minHeight: 92,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md,
    borderWidth: 1,
    borderColor: t.colors.border,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.md,
    ...t.shadow.sm,
  },
  mineCard: {
    borderColor: t.colors.accent,
  },
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 4 },
  mine: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: t.radius.sm, backgroundColor: t.colors.warningSoft },
  selected: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  empty: { opacity: 0.55 },
  pressed: { backgroundColor: t.colors.surfaceTertiary },
}));
