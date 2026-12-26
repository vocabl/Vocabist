import React, { useEffect, useState } from 'react';
import { Platform, Pressable, View } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useReducedMotion, useSharedValue, withDelay, withTiming } from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';

export type ActivityDay = { date: string; answered: number; correct: number; new_words: number };

type Stat = { value: string; label: string };

type Props = {
  days: ActivityDay[];
  stats: Stat[];
  caption?: string;
  variant?: 'card' | 'editorial';
  testID?: string;
};

const DAY_LETTER = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
const DAY_NAME = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const CHART_HEIGHT = 76;

function weekday(iso: string) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1).getDay();
}

function dayDetail(d: ActivityDay, isToday: boolean): string {
  const name = isToday ? 'Today' : DAY_NAME[weekday(d.date)];
  if (d.answered <= 0) return `${name} · No answers recorded`;
  const parts = [`${name} · ${d.answered} ${d.answered === 1 ? 'answer' : 'answers'}`];
  const accuracy = Math.round((d.correct / d.answered) * 100);
  if (Number.isFinite(accuracy)) parts.push(`${accuracy}% accuracy`);
  if (d.new_words > 0) parts.push(`${d.new_words} new`);
  return parts.join(' · ');
}

function ActivityBar({
  targetHeight,
  color,
  index,
  selected,
  reducedMotion,
}: {
  targetHeight: number;
  color: string;
  index: number;
  selected: boolean;
  reducedMotion: boolean;
}) {
  const height = useSharedValue(reducedMotion ? targetHeight : 4);

  useEffect(() => {
    if (reducedMotion) {
      height.set(targetHeight);
      return;
    }
    height.set(withDelay(
      index * 40,
      withTiming(targetHeight, { duration: 480, easing: Easing.out(Easing.cubic) }),
    ));
  }, [targetHeight, index, reducedMotion, height]);

  const animStyle = useAnimatedStyle(() => ({
    height: height.value,
  }));

  return (
    <Animated.View
      style={[
        {
          width: '100%',
          maxWidth: 24,
          borderRadius: 6,
          backgroundColor: color,
          opacity: selected ? 1 : 0.92,
        },
        animStyle,
      ]}
    />
  );
}

/** Seven bars (answers per day, today last in gold) with tappable detail and a short row of real stats. */
export function WeeklyActivity({ days, stats, caption, variant = 'card', testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = !!useReducedMotion();
  const [selectedDate, setSelectedDate] = useState<string | null>(null);

  const max = Math.max(1, ...days.map((d) => d.answered));
  const selectedIndex = selectedDate ? days.findIndex((d) => d.date === selectedDate) : -1;
  const activeCaption = selectedIndex >= 0
    ? dayDetail(days[selectedIndex], selectedIndex === days.length - 1)
    : caption;

  const summary = days
    .map((d) => `${DAY_NAME[weekday(d.date)]}: ${d.answered} answer${d.answered === 1 ? '' : 's'}`)
    .join(', ');

  const onSelectDay = (date: string) => {
    if (Platform.OS !== 'web') Haptics.selectionAsync().catch(() => {});
    setSelectedDate((prev) => (prev === date ? null : date));
  };

  return (
    <View style={variant === 'editorial' ? styles.editorial : styles.card} testID={testID}>
      {activeCaption ? (
        <View style={styles.captionRow} accessibilityLiveRegion="polite">
          <AppText
            variant="caption"
            color={selectedIndex >= 0 ? colors.onSurface : colors.muted}
            style={{ flex: 1 }}
          >
            {activeCaption}
          </AppText>
          {selectedIndex >= 0 ? (
            <AppText variant="overline" color={colors.accent}>Selected</AppText>
          ) : null}
        </View>
      ) : null}
      <View
        style={styles.chart}
        accessibilityLabel={`Answers in the last 7 days. ${summary}`}
      >
        {days.map((d, i) => {
          const isToday = i === days.length - 1;
          const isSelected = d.date === selectedDate;
          const h = d.answered > 0 ? Math.max(8, Math.round((d.answered / max) * CHART_HEIGHT)) : 4;
          const barColor = d.answered > 0
            ? isToday
              ? colors.accent
              : isSelected
              ? colors.brand
              : colors.brandSecondary
            : colors.track;
          return (
            <Pressable
              key={d.date}
              onPress={() => onSelectDay(d.date)}
              accessibilityRole="button"
              accessibilityLabel={dayDetail(d, isToday)}
              accessibilityState={{ selected: isSelected }}
              style={({ pressed }) => [styles.col, isSelected && styles.colSelected, pressed && styles.colPressed]}
            >
              <View style={styles.barArea}>
                <ActivityBar
                  targetHeight={h}
                  color={barColor}
                  index={i}
                  selected={isSelected}
                  reducedMotion={reducedMotion}
                />
              </View>
              <AppText
                variant="overline"
                color={isSelected || isToday ? colors.onSurface : colors.muted}
                style={{ marginTop: 6 }}
              >
                {DAY_LETTER[weekday(d.date)]}
              </AppText>
            </Pressable>
          );
        })}
      </View>
      <View style={styles.stats}>
        {stats.map((s, i) => (
          <React.Fragment key={s.label}>
            {i > 0 ? <View style={styles.divider} /> : null}
            <View style={styles.stat} accessible accessibilityLabel={`${s.label}: ${s.value}`}>
              <AppText variant="heading">{s.value}</AppText>
              <AppText variant="caption" color={colors.muted}>{s.label}</AppText>
            </View>
          </React.Fragment>
        ))}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  editorial: {
    paddingTop: t.spacing.sm,
  },
  captionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: t.spacing.sm,
    minHeight: 20,
  },
  chart: {
    flexDirection: 'row',
    gap: 4,
    marginTop: t.spacing.md,
  },
  col: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 6,
    paddingHorizontal: 2,
    borderRadius: t.radius.sm,
  },
  colSelected: {
    backgroundColor: t.colors.surfaceTertiary,
  },
  colPressed: {
    opacity: 0.75,
  },
  barArea: {
    height: CHART_HEIGHT,
    width: '100%',
    justifyContent: 'flex-end',
    alignItems: 'center',
  },
  stats: {
    flexDirection: 'row',
    marginTop: t.spacing.md,
    paddingTop: t.spacing.md,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
  },
  stat: {
    flex: 1,
    gap: 2,
  },
  divider: {
    width: 1,
    backgroundColor: t.colors.divider,
    marginHorizontal: t.spacing.md,
  },
}));
