import React, { useState } from 'react';
import { View, Switch, Pressable, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { adminApi, ModelInfo } from '@/src/api/admin';
import { ApiError } from '@/src/api/client';
import { AdminHeader, Loading, StatusBadge, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import {
  benchmarkLine, diagnosisFacts, diagnosticExplanation, diagnosticStatus, isBlockedModel, isRetiredModel, lifecycleLabel,
  lifecycleTone, msText, reliabilityText, splitRetired, stateErrorText,
} from '@/src/utils/aiAdmin';

export default function AdminModels() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-models'], queryFn: adminApi.models });
  const [busy, setBusy] = useState<string | null>(null);
  const [pingResult, setPingResult] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [showRetired, setShowRetired] = useState(false);

  const toggle = async (m: ModelInfo) => {
    setBusy(m.key);
    setError(null);
    try { await adminApi.toggleModel(m.key, !m.enabled); await q.refetch(); }
    catch (e) { setError(e instanceof ApiError ? stateErrorText(e.status, e.message, e.detail) : 'The change could not be saved.'); }
    finally { setBusy(null); }
  };
  const ping = async (m: ModelInfo) => {
    setBusy(m.key + ':ping');
    setError(null);
    try {
      const r = await adminApi.pingModel(m.key);
      const line = r.status === 'AVAILABLE'
        ? `OK ${r.latency_ms} ms${r.note ? ` (${r.note})` : ''}`
        : `${r.error || 'failed'}${r.http_status ? ` HTTP ${r.http_status}` : ''}${r.reason || r.detail ? `: ${r.reason || r.detail}` : ''}`;
      setPingResult((p) => ({ ...p, [m.key]: line }));
      await q.refetch();
    } catch (e) {
      setError(e instanceof ApiError ? stateErrorText(e.status, e.message, e.detail) : 'The ping failed.');
    } finally { setBusy(null); }
  };

  // retired models leave the active list: they are shown only in the collapsed history section below
  const { active: models, retired } = splitRetired(q.data?.models ?? []);
  const toneColor = (t: string) => (t === 'ok' ? c.success : t === 'warn' ? c.warning : t === 'bad' ? c.error : c.muted);

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Providers & Models" subtitle="NVIDIA hosted inference" />
      <AppText size={12} color={c.muted}>
        Benchmark figures are Phase 1 measurements on Vocabist's own prompts, not guarantees. Experimental models answer on the
        hosted endpoint but are off by default and in no default route. Ping sends one minimal request to the endpoint that
        matches the model (chat, embeddings, reranking or speech) and counts against the monitoring budget.
      </AppText>
      {error ? <InlineNotice message={error} testID="models-error" /> : null}
      {q.isLoading ? <Loading /> : models.map((m) => (
        <Card key={m.key} padded style={{ gap: 8 }} testID={`model-${m.key}`}>
          <View style={rowStyles.head}>
            <View style={{ flex: 1 }}>
              <AppText weight="semibold" size={15}>{m.display_name}</AppText>
              <AppText size={11} color={c.muted}>{m.model_id}</AppText>
            </View>
            <StatusBadge status={m.status} />
          </View>

          <View style={rowStyles.tags}>
            <Tag label={lifecycleLabel(m.lifecycle)} tone={lifecycleTone(m.lifecycle)} />
            <Tag label={m.provider} tone="brand" />
            {m.family ? <Tag label={m.family} /> : null}
            <Tag label={m.modality} />
            {m.capabilities.map((cap) => <Tag key={cap} label={cap} />)}
          </View>

          {!m.diagnosis && !['available', 'healthy', 'unknown'].includes(diagnosticStatus(m)) ? (
            // an older backend without `diagnosis`: the same facts derived on the device
            <AppText size={12} color={c.onSurfaceTertiary} testID={`reason-${m.key}`}>{diagnosticExplanation(m)}</AppText>
          ) : null}
          {m.diagnosis ? (
            <View style={rowStyles.facts} testID={`diagnosis-${m.key}`}>
              {diagnosisFacts(m.diagnosis).map((f) => (
                <View key={f.label} style={rowStyles.fact}>
                  <AppText size={10} color={c.muted}>{f.label}</AppText>
                  <AppText size={12} weight="medium" color={toneColor(f.tone)}>{f.value}</AppText>
                </View>
              ))}
            </View>
          ) : null}
          {m.diagnosis && m.diagnosis.available !== 'available' && m.diagnosis.available !== 'unknown' ? (
            <View style={{ gap: 2 }} testID={`reason-${m.key}`}>
              <AppText size={12} color={c.onSurfaceTertiary}>{m.diagnosis.reason}</AppText>
              {m.diagnosis.last_error ? <AppText size={11} color={c.muted}>{`Last error: ${m.diagnosis.last_error}`}</AppText> : null}
              {m.diagnosis.recommendation ? <AppText size={11} color={c.warning}>{m.diagnosis.recommendation}</AppText> : null}
            </View>
          ) : null}

          {m.notes ? <AppText size={12} color={c.onSurfaceTertiary}>{m.notes}</AppText> : null}
          <AppText size={12} color={c.muted} testID={`bench-${m.key}`}>{`Benchmark: ${benchmarkLine(m.benchmark_score, m.benchmark_date)}`}</AppText>
          {m.latency_ms ? <AppText size={12} color={c.muted}>{`Latency (median / p95): ${msText(m.latency_ms.median)} / ${msText(m.latency_ms.p95)}`}</AppText> : null}
          {m.reliability ? <AppText size={12} color={c.muted}>{`Reliability: ${reliabilityText(m.reliability)}`}</AppText> : null}
          {typeof m.timeout_s === 'number' ? <AppText size={12} color={c.muted}>{`Timeout: ${m.timeout_s} s`}</AppText> : null}
          {m.routing_blockers && m.routing_blockers.length > 0
            ? <AppText size={12} color={c.warning}>{`Cannot be enabled: ${m.routing_blockers.join('; ')}`}</AppText> : null}

          <View style={rowStyles.footer}>
            <View style={rowStyles.toggle}>
              <AppText size={13} color={c.muted}>Enabled</AppText>
              <Switch
                testID={`toggle-${m.key}`}
                value={m.enabled}
                onValueChange={() => toggle(m)}
                disabled={busy === m.key || isRetiredModel(m) || isBlockedModel(m)}
                trackColor={{ true: c.brand, false: c.borderStrong }}
                thumbColor={c.surfaceSecondary}
              />
            </View>
            <Pressable onPress={() => ping(m)} disabled={!!busy} style={rowStyles.pingBtn} testID={`ping-${m.key}`}>
              <Icon name="access-point" size={16} color={c.brand} />
              <AppText size={12} weight="medium" color={c.brand}>
                {busy === m.key + ':ping' ? 'Pinging…' : 'Ping'}
              </AppText>
            </Pressable>
          </View>
          {pingResult[m.key] ? <AppText size={11} color={c.muted}>Last ping: {pingResult[m.key]}</AppText> : null}
          {(m.failure_count ?? 0) > 0 ? <AppText size={11} color={c.error}>Failures in a row: {m.failure_count}</AppText> : null}
          {m.last_success ? <AppText size={11} color={c.muted}>{`Last success: ${m.last_success.replace('T', ' ').slice(0, 16)} UTC`}</AppText> : null}
        </Card>
      ))}
      {retired.length > 0 ? (
        <Card padded style={{ gap: 6 }} testID="retired-models" onPress={() => setShowRetired((v) => !v)}>
          <View style={rowStyles.head}>
            <AppText weight="medium" size={14} style={{ flex: 1 }}>{`Retired models (${retired.length})`}</AppText>
            <Icon name={showRetired ? 'chevron-up' : 'chevron-down'} size={18} color={c.muted} />
          </View>
          <AppText size={11} color={c.muted}>
            Ended by the provider. They cannot be enabled, routed, pinged or monitored; their usage and audit history is kept.
          </AppText>
          {showRetired ? retired.map((m) => (
            <View key={m.key} style={{ gap: 1 }} testID={`retired-${m.key}`}>
              <AppText size={13} weight="medium">{m.display_name}</AppText>
              <AppText size={11} color={c.muted}>{`${m.model_id} · ${m.retired ?? 'retired'}`}</AppText>
            </View>
          )) : null}
        </Card>
      ) : null}
    </ScrollView>
  );
}

const rowStyles = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'flex-start', gap: 8 },
  tags: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  facts: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  fact: { minWidth: 92 },
  footer: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 4 },
  toggle: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  pingBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 6, paddingHorizontal: 10, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)' },
});
