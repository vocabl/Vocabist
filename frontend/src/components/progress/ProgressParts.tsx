import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { ProgressBar } from '../ProgressBar';

/** A labelled count with a one-line explanation (no card per number). */
export function MeasureRow({ value, label, help, testID }: { value: number | string; label: string; help: string; testID?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.measure} testID={testID} accessible accessibilityLabel={`${label}: ${value}. ${help}`}>
      <AppText variant="title" style={styles.measureValue}>{value}</AppText>
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{label}</AppText>
        <AppText variant="caption" color={colors.muted}>{help}</AppText>
      </View>
    </View>
  );
}

/** "Learned x of y" bar with encountered / mastered as text; tappable. */
export function CoverageRow({
  title, subtitle, available, encountered, learned, mastered, extra, onPress, testID,
}: {
  title: string; subtitle?: string; available: number; encountered: number; learned: number; mastered: number;
  extra?: string; onPress?: () => void; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const detail = `${encountered} seen · ${learned} learned · ${mastered} mastered${extra ? ` · ${extra}` : ''}`;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={!onPress}
      accessibilityRole={onPress ? 'button' : undefined}
      accessibilityLabel={`${title}. ${learned} of ${available} words learned. ${detail}`}
      style={({ pressed }) => [styles.coverage, pressed && { backgroundColor: colors.surfaceTertiary }]}
    >
      <View style={styles.coverageHead}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <AppText variant="bodyStrong" numberOfLines={1}>{title}</AppText>
          {subtitle ? <AppText variant="caption" color={colors.muted}>{subtitle}</AppText> : null}
        </View>
        <AppText variant="caption" color={colors.onSurfaceTertiary}>{learned} / {available} learned</AppText>
        {onPress ? <Icon name="chevron-right" size={20} color={colors.muted} /> : null}
      </View>
      <ProgressBar value={available ? learned / available : 0} height={8} style={{ marginTop: 8 }} />
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>{detail}</AppText>
    </Pressable>
  );
}

/** Compact rate with its count, or a plain explanation when there are too few answers. */
export function RateRow({ label, help, accuracy, correct, total, minAnswers }: {
  label: string; help: string; accuracy: number | null; correct: number; total: number; minAnswers: number;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.rate} accessible accessibilityLabel={`${label}: ${accuracy == null ? 'not enough answers yet' : `${accuracy} percent`}, ${correct} of ${total} correct`}>
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{label}</AppText>
        <AppText variant="caption" color={colors.muted}>{help}</AppText>
      </View>
      <View style={{ alignItems: 'flex-end' }}>
        <AppText variant="heading">{accuracy == null ? '–' : `${accuracy}%`}</AppText>
        <AppText variant="caption" color={colors.muted}>
          {accuracy == null ? (total ? `${total} of ${minAnswers} answers needed` : 'No answers yet') : `${correct} of ${total} correct`}
        </AppText>
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  measure: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.lg, paddingVertical: 12, borderTopWidth: 1, borderTopColor: t.colors.divider },
  measureValue: { minWidth: 56, textAlign: 'right' },
  coverage: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1.5, borderBottomWidth: 3, borderColor: t.colors.border, borderRadius: t.radius.lg,
    paddingHorizontal: t.spacing.lg, paddingVertical: t.spacing.md,
  },
  coverageHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  rate: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingVertical: 12, borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
