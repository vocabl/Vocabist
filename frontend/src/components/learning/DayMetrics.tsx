import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { dayMetricRows, GOAL_EXPLANATION, type GoalSummary } from '@/src/utils/dailyGoal';

/**
 * Words practised, new words learned and reviews completed today, from GET /home/summary
 * (src/utils/dailyGoal.ts). Home, Practice and Profile all use this, so the labels and
 * numbers are the same everywhere.
 */
export function DayMetrics({ today, explain = false, testID = 'day-metrics' }: {
  today: GoalSummary['today']; explain?: boolean; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View testID={testID}>
      {dayMetricRows({ today }).map((r, i) => (
        <View key={r.key} style={[styles.row, i > 0 && styles.divider]} accessible
          accessibilityLabel={`${r.label}: ${r.value}`} testID={`${testID}-${r.key}`}>
          <AppText variant="body" color={i === 0 ? colors.onSurface : colors.onSurfaceTertiary} style={{ flex: 1 }}>{r.label}</AppText>
          <AppText variant={i === 0 ? 'bodyStrong' : 'body'}>{r.value}</AppText>
        </View>
      ))}
      {explain ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }} testID={`${testID}-explanation`}>{GOAL_EXPLANATION}</AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingVertical: 6 },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
