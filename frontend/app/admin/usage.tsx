import React, { useState } from 'react';
import { View, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { adminApi } from '@/src/api/admin';
import { ApiError } from '@/src/api/client';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { Input } from '@/src/components/Input';
import { InlineNotice } from '@/src/components/InlineNotice';
import { AdminHeader, Loading, KeyValue, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import { msText, parseDailyTokens } from '@/src/utils/aiAdmin';

function DistBars({ data, color }: { data: Record<string, number>; color: string }) {
  const { colors: c } = useTheme();
  const entries = Object.entries(data || {}).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  if (entries.length === 0) return <AppText size={12} color={c.muted}>No data yet.</AppText>;
  return (
    <View style={{ gap: 6 }}>
      {entries.map(([k, v]) => (
        <View key={k} style={bStyles.row}>
          <AppText size={12} style={{ width: 130 }} numberOfLines={1}>{k}</AppText>
          <View style={bStyles.track}>
            <View style={[bStyles.fill, { width: `${(v / max) * 100}%`, backgroundColor: color }]} />
          </View>
          <AppText size={12} weight="medium" style={{ width: 32, textAlign: 'right' }}>{v}</AppText>
        </View>
      ))}
    </View>
  );
}

export default function AdminUsage() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-usage'], queryFn: adminApi.usage, refetchInterval: 8000 });
  const bq = useQuery({ queryKey: ['admin-budgets'], queryFn: adminApi.budgets });
  const u = q.data;
  const [budgetTask, setBudgetTask] = useState<string | null>(null);
  const [limitText, setLimitText] = useState('');
  const [saving, setSaving] = useState(false);
  const [budgetError, setBudgetError] = useState<string | null>(null);

  const saveBudget = async () => {
    if (!budgetTask) return;
    const parsed = parseDailyTokens(limitText);
    if (!parsed.ok) { setBudgetError(parsed.error); return; }
    setSaving(true);
    setBudgetError(null);
    try {
      const current = (bq.data?.budgets ?? []).find((b) => b.task === budgetTask);
      await adminApi.setBudget(budgetTask, parsed.value, current?.version);
      await bq.refetch();
      setBudgetTask(null);
      setLimitText('');
    } catch (e) {
      setBudgetError(e instanceof ApiError ? e.message : 'The limit could not be saved.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="AI Usage" subtitle="Observability (real data only)" />
      {q.isLoading || !u ? <Loading /> : (
        <>
          <Card padded style={{ gap: 2 }}>
            <KeyValue k="Requests total" v={u.requests_total} />
            <KeyValue k="Requests today" v={u.requests_today} />
            <KeyValue k="Requests this week" v={u.requests_week} />
            <KeyValue k="Success rate" v={`${u.success_rate}%`} color={c.success} />
            <KeyValue k="Failure rate" v={`${u.failure_rate}%`} color={c.error} />
            <KeyValue k="Fallback rate" v={`${u.fallback_rate}%`} color={c.warning} />
            <KeyValue k="Avg latency" v={u.avg_latency_ms != null ? `${u.avg_latency_ms} ms` : '—'} />
            <KeyValue k="Tokens" v={u.total_tokens != null ? u.total_tokens : u.token_info} />
            <KeyValue k="Estimated cost" v={u.estimated_cost} />
            {typeof u.rate_limit_events === 'number' ? <KeyValue k="Rate-limit events" v={u.rate_limit_events} color={c.warning} /> : null}
            {typeof u.retries_total === 'number' ? <KeyValue k="Same-model retries" v={u.retries_total} /> : null}
          </Card>

          {u.tokens ? (
            <>
              <AppText weight="medium" size={15} style={styles.sectionTitle}>Tokens</AppText>
              <Card padded style={{ gap: 2 }} testID="usage-tokens">
                <KeyValue k="Reported by the provider" v={`${u.tokens.reported.total} (${u.tokens.reported.calls} calls)`} />
                <KeyValue k="Estimated by the gateway" v={`${u.tokens.estimated.total} (${u.tokens.estimated.calls} calls)`} color={c.warning} />
                <KeyValue k="Calls with estimated tokens" v={`${u.tokens.estimated_call_share_pct}%`} />
                <AppText size={11} color={c.muted} style={{ marginTop: 6 }}>{u.tokens.note}</AppText>
                <AppText size={11} color={c.muted}>{u.pricing?.billing_model ?? 'No verified price is configured, so no cost is shown. Nothing here is a bill.'}</AppText>
              </Card>
            </>
          ) : null}

          {u.by_model_detail && Object.keys(u.by_model_detail).length > 0 ? (
            <>
              <AppText weight="medium" size={15} style={styles.sectionTitle}>Per model</AppText>
              {Object.entries(u.by_model_detail).map(([model, d]) => (
                <Card key={model} padded style={{ gap: 2 }} testID={`usage-model-${model}`}>
                  <AppText weight="semibold" size={13}>{model}</AppText>
                  <KeyValue k="Calls" v={`${d.calls} (${d.failed} failed, ${d.success_rate}% ok)`} />
                  <KeyValue k="Served as a fallback" v={d.fallback_calls} />
                  <KeyValue k="Retries / rate limits" v={`${d.retries} / ${d.rate_limit_events}`} />
                  <KeyValue k="Tokens reported / estimated" v={`${d.total_tokens_reported} / ${d.tokens_estimated}`} />
                  <KeyValue k="Average latency" v={msText(d.avg_latency_ms)} />
                </Card>
              ))}
            </>
          ) : null}

          <AppText weight="medium" size={15} style={styles.sectionTitle}>Daily token budgets</AppText>
          <Card padded style={{ gap: 6 }} testID="usage-budgets">
            {bq.isLoading ? <Loading /> : (bq.data?.budgets ?? []).map((b) => (
              <KeyValue key={b.task} k={b.task.replace(/_/g, ' ')}
                v={b.daily_limit === null ? `no limit (${b.used_today} used today)` : `${b.used_today} / ${b.daily_limit}${b.exhausted ? ' (exhausted)' : ''}`}
                color={b.exhausted ? c.error : undefined} />
            ))}
            {bq.data ? <AppText size={11} color={c.muted}>{bq.data.note}</AppText> : null}
            <AppText size={12} weight="medium" style={{ marginTop: 8 }}>Set a limit</AppText>
            <View style={bStyles.chips}>
              {(bq.data?.budgets ?? []).map((b) => (
                <Chip key={b.task} label={b.task.replace(/_/g, ' ')} selected={budgetTask === b.task}
                  onPress={() => { setBudgetTask(b.task); setBudgetError(null); setLimitText(b.daily_limit ? String(b.daily_limit) : ''); }} />
              ))}
            </View>
            {budgetTask ? (
              <>
                <Input label={`Daily tokens for ${budgetTask.replace(/_/g, ' ')} (0 = no limit)`} keyboardType="number-pad"
                  value={limitText} onChangeText={setLimitText} testID="budget-limit" />
                {budgetError ? <InlineNotice message={budgetError} testID="budget-error" /> : null}
                <Button label="Save limit" size="md" loading={saving} onPress={saveBudget} testID="budget-save" />
              </>
            ) : null}
          </Card>

          <AppText weight="medium" size={15} style={styles.sectionTitle}>By model</AppText>
          <Card padded><DistBars data={u.by_model} color={c.brand} /></Card>

          <AppText weight="medium" size={15} style={styles.sectionTitle}>By task</AppText>
          <Card padded><DistBars data={u.by_task} color={c.brandSecondary} /></Card>

          <AppText weight="medium" size={15} style={styles.sectionTitle}>By provider</AppText>
          <Card padded><DistBars data={u.by_provider} color={c.info} /></Card>
        </>
      )}
    </ScrollView>
  );
}

const bStyles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  track: { flex: 1, height: 10, borderRadius: 5, backgroundColor: 'rgba(135,146,165,0.16)', overflow: 'hidden' },
  fill: { height: '100%', borderRadius: 5 },
});
