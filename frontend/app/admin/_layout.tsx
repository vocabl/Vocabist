import React from 'react';
import { View } from 'react-native';
import { Redirect, Stack, useRouter } from 'expo-router';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { EmptyState } from '@/src/components/EmptyState';
import { Loading } from '@/src/components/admin/AdminUI';
import { useIsAdmin } from '@/src/api/admin';

/** The server enforces admin access on every route; this guard only keeps non-admins out of
 * screens that would show nothing but errors. */
export default function AdminLayout() {
  const { isAdmin, loading, isError, refetch } = useIsAdmin();
  const { colors: c } = useTheme();
  const router = useRouter();
  if (loading) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', backgroundColor: c.surface }} testID="admin-guard-loading">
        <Loading />
        <AppText size={12} color={c.muted} style={{ textAlign: 'center' }}>Checking access…</AppText>
      </View>
    );
  }
  if (isError) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', padding: 24, backgroundColor: c.surface }} testID="admin-guard-error">
        <EmptyState
          icon="shield-alert-outline"
          title="Couldn't verify admin access"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void refetch(); }, testID: 'admin-guard-retry' }}
          secondaryAction={{ label: 'Go back', onPress: () => router.replace('/(tabs)/profile') }}
        />
      </View>
    );
  }
  if (!isAdmin) return <Redirect href="/(tabs)/profile" />;
  return <Stack screenOptions={{ headerShown: false }} />;
}
