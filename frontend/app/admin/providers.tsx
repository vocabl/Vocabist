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
import { msText } from '@/src/utils/aiAdmin';

/**
 * Which external providers are configured. The server reports setting names only, never values,
 * and does not call the providers; "Configured" means the settings are present.
 */
export default function AdminProviders() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-provider-readiness'], queryFn: adminApi.providerReadiness });
  const pq = useQuery({ queryKey: ['admin-ai-providers'], queryFn: adminApi.providers });
  const hq = useQuery({ queryKey: ['admin-ai-health'], queryFn: adminApi.aiHealth });
  const d = q.data;

  return (
    <ScrollView style={styles.scroll}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}
      refreshControl={<RefreshControl refreshing={q.isFetching && !q.isLoading} onRefresh={q.refetch} tintColor={c.brand} />}>
      <AdminHeader title="Provider readiness"
        subtitle={d ? `${d.summary.configured} of ${d.summary.total} configured` : 'External services'} />
      <AppText weight="medium" size={15} style={styles.sectionTitle}>AI inference</AppText>
      {pq.isLoading ? <Loading /> : (pq.data?.providers ?? []).map((p) => (
        <Card key={p.provider} padded style={{ gap: 6 }} testID={`ai-provider-${p.provider}`}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <AppText weight="semibold" size={15} style={{ flex: 1 }}>{p.provider}</AppText>
            <Tag label={p.configured ? (p.status === 'AVAILABLE' ? 'Available' : 'No call yet') : 'Not configured'} tone={p.configured ? 'brand' : 'warn'} />
          </View>
          {p.capabilities && p.capabilities.length ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
              {p.capabilities.map((cap) => <Tag key={cap} label={cap} />)}
            </View>
          ) : null}
          {(p.endpoints ?? []).map((e) => <AppText key={e.purpose} size={12} color={c.muted}>{`${e.purpose}: ${e.host}`}</AppText>)}
          <AppText size={12} color={c.muted}>
            {`${p.models_active ?? 0} active, ${p.models_experimental ?? 0} experimental, ${p.models_retired ?? 0} retired`}
          </AppText>
          <AppText size={12} color={c.muted}>{`Last successful call: ${p.last_health_check ?? 'none observed'}`}</AppText>
        </Card>
      ))}
      <AppText size={12} color={c.muted}>
        Credentials are server-side settings and are never shown. "Available" means a real call succeeded; no status is reported that has not been observed.
      </AppText>

      <AppText weight="medium" size={15} style={styles.sectionTitle}>Model health</AppText>
      {hq.isLoading ? <Loading /> : (
        <Card padded style={{ gap: 8 }} testID="ai-health">
          {(hq.data?.models ?? []).map((m) => (
            <View key={m.model} style={{ gap: 2 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <AppText size={13} weight="medium" style={{ flex: 1 }}>{m.display_name}</AppText>
                <Tag label={m.circuit.state === 'closed' ? 'Circuit closed' : m.circuit.state === 'open' ? `Circuit open (${m.circuit.retry_in_s ?? '?'} s)` : 'Circuit half-open'}
                  tone={m.circuit.state === 'closed' ? 'neutral' : 'warn'} />
              </View>
              <AppText size={11} color={c.muted}>{`${m.status} · last success ${m.last_success ?? 'none'} · last latency ${msText(m.last_latency_ms)} · ${m.failure_count} failures`}</AppText>
            </View>
          ))}
          {hq.data ? (
            <AppText size={11} color={c.muted}>
              {hq.data.breaker.enabled
                ? `A model is skipped for ${hq.data.breaker.cooldown_s} s after ${hq.data.breaker.threshold} consecutive timeouts, connection errors or provider errors.`
                : 'The circuit breaker is switched off.'}
            </AppText>
          ) : null}
        </Card>
      )}

      <AppText weight="medium" size={15} style={styles.sectionTitle}>Other services</AppText>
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
