import React from 'react';
import { View } from 'react-native';
import { Redirect, Stack } from 'expo-router';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Loading } from '@/src/components/admin/AdminUI';
import { useIsAdmin } from '@/src/api/admin';

/** The server enforces admin access on every route; this guard only keeps non-admins out of
 * screens that would show nothing but errors. */
export default function AdminLayout() {
  const { isAdmin, loading } = useIsAdmin();
  const { colors: c } = useTheme();
  if (loading) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', backgroundColor: c.background }} testID="admin-guard-loading">
        <Loading />
        <AppText size={12} color={c.muted} style={{ textAlign: 'center' }}>Checking access…</AppText>
      </View>
    );
  }
  if (!isAdmin) return <Redirect href="/(tabs)/profile" />;
  return <Stack screenOptions={{ headerShown: false }} />;
}
