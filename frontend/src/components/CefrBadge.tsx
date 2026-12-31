import React from 'react';
import { View } from 'react-native';
import { cefrTones, makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';

function bandTone(level: string, scheme: 'light' | 'dark') {
  const bank = cefrTones[scheme];
  const band = level.toUpperCase()[0];
  if (band === 'A') return bank.A;
  if (band === 'C') return bank.C;
  return bank.B;
}

export function CefrBadge({ level, small }: { level?: string | null; small?: boolean }) {
  const styles = useStyles();
  const { scheme } = useTheme();
  if (!level) return null;
  const tone = bandTone(level, scheme);
  return (
    <View style={[styles.badge, small && styles.small, { backgroundColor: tone.bg }]}>
      <AppText weight="semibold" size={small ? 11 : 12} color={tone.ink} style={{ letterSpacing: 0.3 }}>
        {level}
      </AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  badge: {
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: t.radius.sm,
    alignSelf: 'flex-start',
  },
  small: { paddingHorizontal: 7, paddingVertical: 2 },
}));
