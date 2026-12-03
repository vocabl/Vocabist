import React from 'react';
import { View, Pressable, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';

type Props = {
  message: string;
  tone?: 'error' | 'info';
  icon?: React.ComponentProps<typeof Icon>['name'];
  action?: { label: string; onPress: () => void; testID?: string };
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

/** Quiet one-line notice for a section that could not load (keeps the rest of the screen usable). */
export function InlineNotice({ message, tone = 'error', icon, action, style, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const fg = tone === 'error' ? colors.onErrorSoft : colors.onSurfaceTertiary;
  return (
    <View
      testID={testID}
      accessibilityLiveRegion="polite"
      style={[styles.wrap, { backgroundColor: tone === 'error' ? colors.errorSoft : colors.neutralSoft }, style]}
    >
      <Icon name={icon ?? (tone === 'error' ? 'alert-circle-outline' : 'information-outline')} size={20} color={fg} />
      <AppText variant="caption" color={fg} style={{ flex: 1 }}>{message}</AppText>
      {action ? (
        <Pressable
          testID={action.testID}
          onPress={action.onPress}
          accessibilityRole="button"
          hitSlop={8}
          style={({ pressed }) => [styles.action, pressed && { opacity: 0.6 }]}
        >
          <AppText variant="label" color={fg} style={{ textDecorationLine: 'underline' }}>{action.label}</AppText>
        </Pressable>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm,
    paddingHorizontal: t.spacing.md, paddingVertical: t.spacing.sm, borderRadius: t.radius.md, minHeight: t.layout.minTouch,
  },
  action: { minHeight: t.layout.minTouch, justifyContent: 'center', paddingHorizontal: t.spacing.xs },
}));
