import React from 'react';
import { View, RefreshControl } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { adminApi } from '@/src/api/admin';
import { AdminHeader, Loading, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';

/**
 * Which external providers are configured. The server reports setting names only, never values,
 * and does not call the providers; "Configured" means the settings are present.
 */
export default function AdminProviders() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-provider-readiness'], queryFn: adminApi.providerReadiness });
  const d = q.data;

  return (
    <ScrollView style={styles.scroll}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}
      refreshControl={<RefreshControl refreshing={q.isFetching && !q.isLoading} onRefresh={q.refetch} tintColor={c.brand} />}>
      <AdminHeader title="Provider readiness"
        subtitle={d ? `${d.summary.configured} of ${d.summary.total} configured` : 'External services'} />
      {q.isLoading ? <Loading /> : q.isError || !d ? (
        <AppText size={13} color={c.error} testID="providers-error">Could not load provider readiness. Pull to retry.</AppText>
      ) : (
        <>
          <AppText size={12} color={c.muted}>{d.note}</AppText>
          {d.providers.map((p) => (
            <Card key={p.id} padded style={{ gap: 6 }} testID={`provider-${p.id}`}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <AppText weight="semibold" size={15} style={{ flex: 1 }}>{p.label}</AppText>
                <Tag label={p.configured ? 'Configured' : 'Not configured'} tone={p.configured ? 'brand' : 'warn'} />
              </View>
              {p.missing.length ? (
                <AppText size={12} color={c.onSurfaceTertiary}>{`Missing settings: ${p.missing.join(', ')}`}</AppText>
              ) : null}
              {p.requirements.length ? (
                <AppText size={12} color={c.onSurfaceTertiary}>{`Also needed: ${p.requirements.join('; ')}`}</AppText>
              ) : null}
              <AppText size={12} color={c.muted}>{`Used for: ${p.affects.join(', ')}`}</AppText>
              {!p.configured ? <AppText size={12} color={c.muted}>{`Until then: ${p.without_it}`}</AppText> : null}
            </Card>
          ))}
          <AppText size={12} color={c.muted}>
            Settings are environment variables on the backend service. See docs/PROVIDER_CONFIGURATION.md.
          </AppText>
        </>
      )}
    </ScrollView>
  );
}
