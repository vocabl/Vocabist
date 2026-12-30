import React from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { Icon } from '../Icon';
import { ProgressBar } from '../ProgressBar';

type Props = {
  title: string;
  /** 0-based index of the current question */
  index: number;
  total: number;
  modeLabel?: string;
  onClose: () => void;
};

/** Close button, session title, "3 of 10" and a crisp Coral-accented progress bar. */
export function SessionHeader({ title, index, total, modeLabel, onClose }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const n = Math.min(index + 1, total);
  return (
    <View style={styles.wrap}>
      <View style={styles.row}>
        <Pressable
          testID="close-session-button"
          onPress={onClose}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Leave session"
          accessibilityHint="Your answers so far are saved"
          style={styles.close}
        >
          <Icon name="close" size={24} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <AppText variant="label" numberOfLines={1}>{title}</AppText>
          {modeLabel ? <AppText variant="caption" color={colors.brand}>{modeLabel}</AppText> : null}
        </View>
        {total ? (
          <View style={styles.counterPill}>
            <AppText variant="caption" weight="bold" color={colors.onSurfaceSecondary} testID="session-counter">
              {`${n} / ${total}`}
            </AppText>
          </View>
        ) : (
          <AppText variant="caption" color={colors.muted} testID="session-counter" />
        )}
      </View>
      <ProgressBar
        value={total ? index / total : 0}
        height={10}
        color={colors.accent}
        accessibilityLabel={`Question ${n} of ${total}`}
        style={{ marginTop: 10 }}
        testID="session-progress"
      />
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { paddingBottom: t.spacing.md },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  close: { width: t.layout.minTouch, height: t.layout.minTouch, alignItems: 'center', justifyContent: 'center', marginLeft: -10 },
  counterPill: {
    paddingHorizontal: 10, paddingVertical: 4, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
}));
