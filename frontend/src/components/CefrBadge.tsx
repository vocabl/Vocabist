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
export function CefrBadge({ level, small }: { level?: string | null; small?: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  if (!level) return null;
  return (
    <View style={[styles.badge, small && styles.small, { backgroundColor: colors.brandTertiary }]}>
      <AppText weight="semibold" size={small ? 11 : 12} color={CEFR_COLORS[level] ?? colors.onBrandTertiary}>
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
