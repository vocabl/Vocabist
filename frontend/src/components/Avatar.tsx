import React from 'react';
import { Pressable, View } from 'react-native';
import { Image } from 'expo-image';
import { useTheme } from '@/src/theme';
import { AppText } from './AppText';

type Props = {
  name?: string | null;
  picture?: string | null;
  size?: number;
  onPress?: () => void;
  testID?: string;
  accessibilityLabel?: string;
};

function initials(name?: string | null) {
  const parts = (name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

/** Student avatar: profile photo when available, otherwise initials on a soft tint. */
export function Avatar({ name, picture, size = 44, onPress, testID, accessibilityLabel }: Props) {
  const { colors } = useTheme();
  const circle = { width: size, height: size, borderRadius: size / 2 };
  const content = picture ? (
    <Image source={picture} style={circle} contentFit="cover" accessibilityIgnoresInvertColors />
  ) : (
    <View style={[circle, { backgroundColor: colors.brandTertiary, alignItems: 'center', justifyContent: 'center' }]}>
      <AppText weight="semibold" size={Math.round(size * 0.38)} color={colors.onBrandTertiary}>{initials(name)}</AppText>
    </View>
  );
  if (!onPress) return content;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      hitSlop={6}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? 'Open profile'}
      style={({ pressed }) => (pressed ? { opacity: 0.7 } : null)}
    >
      {content}
    </Pressable>
  );
}
