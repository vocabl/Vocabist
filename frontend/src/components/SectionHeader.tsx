import React from 'react';
import { View, Pressable, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';

type Props = {
  title: string;
  subtitle?: string;
  action?: { label: string; onPress: () => void; testID?: string; accessibilityLabel?: string };
  style?: StyleProp<ViewStyle>;
};

/** Section title used on every destination, with an optional text action ("See all"). */
export function SectionHeader({ title, subtitle, action, style }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.row, style]}>
      <View style={{ flex: 1 }}>
        <AppText variant="heading" accessibilityRole="header">{title}</AppText>
        {subtitle ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{subtitle}</AppText> : null}
      </View>
      {action ? (
        <Pressable
          testID={action.testID}
          onPress={action.onPress}
          accessibilityRole="button"
          accessibilityLabel={action.accessibilityLabel ?? action.label}
          hitSlop={8}
          style={({ pressed }) => [styles.action, pressed && { opacity: 0.6 }]}
        >
          <AppText variant="label" color={colors.brand}>{action.label}</AppText>
        </Pressable>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  row: { flexDirection: 'row', alignItems: 'flex-end', gap: t.spacing.md, marginBottom: t.spacing.md },
  action: { minHeight: t.layout.minTouch, justifyContent: 'flex-end', paddingBottom: 2, paddingLeft: t.spacing.sm },
}));
