import React from 'react';
import { RefreshControl, View, StyleProp, ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { ScrollView } from '@/src/components/Scrollable';

type Props = {
  children: React.ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  testID?: string;
  contentStyle?: StyleProp<ViewStyle>;
  /** Drawn above the scroll content (for example the Raman bubble). Not inside the scroller. */
  overlay?: React.ReactNode;
};

/**
 * Standard scrolling screen for tab destinations: warm surface, top safe area,
 * shared horizontal padding, and content capped/centred on wide screens.
 * Bottom inset is the tab bar's job (it includes the system navigation inset).
 */
export function Screen({ children, refreshing = false, onRefresh, testID, contentStyle, overlay }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <View style={styles.container}>
      <ScrollView
        testID={testID}
        style={styles.container}
        contentContainerStyle={[styles.content, { paddingTop: insets.top + 12, paddingBottom: 28 }, contentStyle]}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
        refreshControl={
          onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.brand} colors={[colors.brand]} /> : undefined
        }
      >
        {children}
      </ScrollView>
      {overlay}
    </View>
  );
}

/** Large page title with an optional supporting line and trailing accessory. */
export function ScreenHeader({
  title, subtitle, eyebrow, right, testID,
}: { title: string; subtitle?: string; eyebrow?: string; right?: React.ReactNode; testID?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.header} testID={testID}>
      <View style={{ flex: 1 }}>
        {eyebrow ? <AppText variant="body" color={colors.muted}>{eyebrow}</AppText> : null}
        <AppText variant="display" accessibilityRole="header" numberOfLines={2}>{title}</AppText>
        {subtitle ? <AppText variant="body" color={colors.muted} style={{ marginTop: 4 }}>{subtitle}</AppText> : null}
      </View>
      {right}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  content: {
    paddingHorizontal: t.layout.screenPadding,
    paddingBottom: t.spacing.xxl,
    width: '100%',
    maxWidth: t.layout.maxContentWidth,
    alignSelf: 'center',
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, marginBottom: t.spacing.xl },
}));
