import React from 'react';
import { View, ActivityIndicator } from 'react-native';
import { useTheme } from '@/src/theme';

// The root URL '/'. Only a placeholder: the root layout (RootNav) is the single owner of
// startup navigation and moves the user to Welcome, Onboarding or Home once both the
// session and the navigator are ready. If that ever fails, the root layout's stall panel
// replaces this spinner with diagnostics and a way out.
export default function Index() {
  const { colors } = useTheme();
  return (
    <View testID="root-placeholder" style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface }}>
      <ActivityIndicator color={colors.brand} />
    </View>
  );
}
