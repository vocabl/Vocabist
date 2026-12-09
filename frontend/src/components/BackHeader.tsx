import React from 'react';
import { Pressable, View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';

/**
 * Back arrow and page title for a pushed screen. Back returns to the previous screen; opened
 * from a link with no history, it goes to `fallback` (Profile by default).
 */
export function BackHeader({ title, subtitle, fallback = '/(tabs)/profile', testID }: {
  title: string; subtitle?: string; fallback?: string; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  return (
    <View style={styles.wrap}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace(fallback as Href))}
        hitSlop={10} accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID={testID ? `${testID}-back` : undefined}>
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText variant="display" accessibilityRole="header" testID={testID}>{title}</AppText>
      {subtitle ? <AppText variant="body" color={colors.muted} style={{ marginTop: 4 }}>{subtitle}</AppText> : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { marginBottom: t.spacing.xl },
  back: { width: 40, height: 40, justifyContent: 'center', marginLeft: -t.spacing.sm, marginBottom: t.spacing.sm },
}));
