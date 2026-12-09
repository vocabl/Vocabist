import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';

// Text colour per band on the blue-grey badge (palette shades; all above 4.5:1 contrast).
const CEFR_COLORS: Record<string, string> = {
  A1: '#44546D', A2: '#44546D',
  B1: '#0B2545', B2: '#0B2545',
  C1: '#7A4E12', C2: '#7A4E12',
};
// Dark theme: the same bands from theme tokens (A quieter, B brand, C warm), above 4.5:1 on
// the dark badge.
function bandColor(level: string, t: ReturnType<typeof useTheme>): string {
  if (t.scheme === 'light') return CEFR_COLORS[level] ?? t.colors.onBrandTertiary;
  const band = level[0];
  return band === 'A' ? t.colors.onSurfaceTertiary : band === 'C' ? t.colors.onWarningSoft : t.colors.onBrandTertiary;
}
export function CefrBadge({ level, small }: { level?: string | null; small?: boolean }) {
  const styles = useStyles();
  const theme = useTheme();
  const { colors } = theme;
  if (!level) return null;
  return (
    <View style={[styles.badge, small && styles.small, { backgroundColor: colors.brandTertiary }]}>
      <AppText weight="semibold" size={small ? 11 : 12} color={bandColor(level, theme)}>
        {level}
      </AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  badge: {
    paddingHorizontal: t.spacing.sm,
    paddingVertical: 3,
    borderRadius: t.radius.sm,
    alignSelf: 'flex-start',
  },
  small: { paddingHorizontal: 6, paddingVertical: 2 },
}));
