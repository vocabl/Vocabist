import React from 'react';
import { View, ActivityIndicator } from 'react-native';
import { Redirect, type Href } from 'expo-router';
import { useAuth } from '@/src/auth/AuthContext';
import { routeFor } from '@/src/startup/startup';
import { colors } from '@/src/theme';

// The root URL '/'. This screen is only a placeholder: as soon as the session is known it
// sends the user to Welcome, Onboarding or Home. (Before this, a signed-in user who opened
// the app fresh stayed here forever, because no redirect matched the root URL.)
export default function Index() {
  const { user, status } = useAuth();
  const target = routeFor(status, user, undefined);
  if (target) return <Redirect href={target as Href} />;
  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface }}>
      <ActivityIndicator color={colors.brand} />
    </View>
  );
}
