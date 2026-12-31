import React from 'react';
import { View, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';

type Props = {
  title: string;
  /** Short line under the title explaining the section. */
  hint?: string;
  /** Optional compact control rendered inline on the right of the section title. */
  rightAction?: React.ReactNode;
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  testID?: string;
  onLayout?: (y: number) => void;
};

/** One step of the word lesson: a divider, a heading and its content (no card). */
export function LessonSection({ title, hint, rightAction, children, style, testID, onLayout }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.section, style]} testID={testID} onLayout={onLayout ? (e) => onLayout(e.nativeEvent.layout.y) : undefined}>
      <View style={styles.headRow}>
        <AppText variant="heading" accessibilityRole="header" style={{ flex: 1 }}>{title}</AppText>
        {rightAction ?? null}
      </View>
      {hint ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{hint}</AppText> : null}
      <View style={{ marginTop: 14 }}>{children}</View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  section: {
    marginTop: t.spacing.xl,
    paddingTop: t.spacing.xl,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
  },
  headRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: t.spacing.sm,
  },
}));
