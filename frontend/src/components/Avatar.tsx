import React, { useState } from 'react';
import { Pressable, View } from 'react-native';
import { Image } from 'expo-image';
import { useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { useAvatarSource } from '@/src/hooks/useAvatarSource';
import { initials } from '@/src/utils/avatar';

type Props = {
  name?: string | null;
  picture?: string | null;
  size?: number;
  onPress?: () => void;
  testID?: string;
  accessibilityLabel?: string;
  /** A photo to show instead (the preview before saving). */
  previewUri?: string | null;
};

/** Student avatar: the profile photo when there is one (own upload or Google), otherwise
 * initials on a soft tint. A photo that fails to load falls back to initials. */
export function Avatar({ name, picture, size = 44, onPress, testID, accessibilityLabel, previewUri }: Props) {
  const { colors } = useTheme();
  const fromProfile = useAvatarSource(previewUri ? null : picture);
  const source = previewUri ?? fromProfile;
  const [failed, setFailed] = useState<string | null>(null);
  const circle = { width: size, height: size, borderRadius: size / 2 };
  const content = source && failed !== source ? (
    <Image source={source} style={[circle, { backgroundColor: colors.brandTertiary }]} contentFit="cover"
      accessibilityIgnoresInvertColors onError={() => setFailed(source)} testID={testID ? `${testID}-photo` : undefined} />
  ) : (
    <View style={[circle, { backgroundColor: colors.brandTertiary, alignItems: 'center', justifyContent: 'center' }]}
      testID={testID ? `${testID}-initials` : undefined}>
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
