import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';

export type ActivityDay = { date: string; answered: number; correct: number; new_words: number };

type Stat = { value: string; label: string };

type Props = {
  days: ActivityDay[];
  stats: Stat[];
  caption?: string;
  testID?: string;
};

const DAY_LETTER = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
const DAY_NAME = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const CHART_HEIGHT = 72;

function weekday(iso: string) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1).getDay();
}

/** Seven small bars (answers per day, today last) with a short row of real stats. */
export function WeeklyActivity({ days, stats, caption, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const max = Math.max(1, ...days.map((d) => d.answered));
  const summary = days
    .map((d) => `${DAY_NAME[weekday(d.date)]}: ${d.answered} answer${d.answered === 1 ? '' : 's'}`)
    .join(', ');
  return (
    <View style={styles.card} testID={testID}>
      {caption ? <AppText variant="caption" color={colors.muted}>{caption}</AppText> : null}
      <View
        style={styles.chart}
        accessible
        accessibilityRole="image"
        accessibilityLabel={`Answers in the last 7 days. ${summary}`}
      >
        {days.map((d, i) => {
          const isToday = i === days.length - 1;
          const h = d.answered > 0 ? Math.max(6, Math.round((d.answered / max) * CHART_HEIGHT)) : 3;
          return (
            <View key={d.date} style={styles.col}>
              <View style={styles.barArea}>
                <View
                  style={{
                    height: h,
                    width: '100%',
                    maxWidth: 22,
                    borderRadius: 6,
                    backgroundColor: d.answered > 0 ? (isToday ? colors.brand : colors.brandSecondary) : colors.track,
                  }}
                />
              </View>
              <AppText variant="overline" color={isToday ? colors.onSurface : colors.muted} style={{ marginTop: 6 }}>
                {DAY_LETTER[weekday(d.date)]}
              </AppText>
            </View>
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
  },
  chart: { flexDirection: 'row', gap: t.spacing.sm, marginTop: t.spacing.md },
  col: { flex: 1, alignItems: 'center' },
  barArea: { height: CHART_HEIGHT, width: '100%', justifyContent: 'flex-end', alignItems: 'center' },
  stats: { flexDirection: 'row', marginTop: t.spacing.lg, paddingTop: t.spacing.md, borderTopWidth: 1, borderTopColor: t.colors.divider },
  stat: { flex: 1, gap: 2 },
  divider: { width: 1, backgroundColor: t.colors.divider, marginHorizontal: t.spacing.md },
}));
