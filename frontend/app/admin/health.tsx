import React, { useState } from 'react';
import { View, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { InlineNotice } from '@/src/components/InlineNotice';
import { adminApi } from '@/src/api/admin';
import { ApiError } from '@/src/api/client';
import { AdminHeader, Loading, KeyValue, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import { MONITOR_INTERVALS, healthLabel, healthTone, intervalText, isProblem, msText } from '@/src/utils/aiAdmin';

function when(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

export default function AdminModelHealth() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-monitor'], queryFn: adminApi.monitor, refetchInterval: 15000 });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const d = q.data;

  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    setError(null);
    try {
      await fn();
      await q.refetch();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The request failed.');
    } finally {
      setBusy(null);
    }
  };

  const toneColor = (s: string) => {
    const t = healthTone(s);
    return t === 'ok' ? c.success : t === 'warn' ? c.warning : t === 'bad' ? c.error : c.muted;
  };
  const problems = (d?.models ?? []).filter((m) => m.monitoring_enabled && isProblem(m.status));

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="AI Model Health" subtitle="Availability checks (a minimal request per model)" />
      {q.isLoading || !d ? <Loading /> : (
        <>
          {problems.length ? (
            <InlineNotice message={`Unavailable or failing: ${problems.map((m) => m.display_name).join(', ')}`} testID="health-alert" />
          ) : null}
          {error ? <InlineNotice message={error} testID="health-error" /> : null}
          <Card padded style={{ gap: 6 }}>
            <KeyValue k="Monitoring" v={d.settings.enabled ? 'On' : 'Off'} />
            <KeyValue k="Default interval" v={intervalText(d.settings.default_interval_s)} />
            <KeyValue k="Background scheduler" v={d.scheduler.running ? 'Running on this instance' : 'Not running here'} />
            <View style={s.chips}>
              <Button label={d.settings.enabled ? 'Turn monitoring off' : 'Turn monitoring on'} size="md" variant="secondary"
                loading={busy === '__global'} onPress={() => run('__global', () => adminApi.monitorSetGlobal({ enabled: !d.settings.enabled }))} />
            </View>
            <View style={s.chips}>
              {MONITOR_INTERVALS.map((i) => (
                <Chip key={i} label={intervalText(i)} selected={d.settings.default_interval_s === i}
                  onPress={() => run('__global', () => adminApi.monitorSetGlobal({ default_interval_s: i }))} />
              ))}
            </View>
            <AppText size={11} color={c.muted}>
              {d.scheduler.scope}. Checks are counted apart from normal usage, up to {d.token_budget.default_daily_tokens.toLocaleString('en-GB')} tokens a day.
              History is kept {d.retention.days} days.
            </AppText>
          </Card>

          {d.models.map((m) => (
            <Card key={m.model} padded style={{ gap: 2 }} testID={`health-${m.model}`}>
              <AppText weight="semibold" size={14}>{m.display_name}</AppText>
              <KeyValue k="Status" v={healthLabel(m.status)} color={toneColor(m.status)} />
              <KeyValue k="Last checked" v={when(m.last_checked)} />
              <KeyValue k="Latency" v={msText(m.latency_ms)} />
              <KeyValue k="Failures in a row" v={m.consecutive_failures} color={m.consecutive_failures ? c.error : undefined} />
              <KeyValue k="Last success" v={when(m.last_success)} />
              {m.error ? <AppText size={12} color={c.error}>{m.error}</AppText> : null}
              {m.paused_reason ? <AppText size={12} color={c.muted}>Paused: {m.paused_reason}</AppText> : null}
              <View style={s.chips}>
                <Button label="Check now" size="md" variant="secondary" loading={busy === m.model}
                  onPress={() => run(m.model, () => adminApi.monitorCheck(m.model))} testID={`check-${m.model}`} />
                <Button label={m.monitoring_enabled ? `Monitoring on, ${intervalText(m.interval_s)}` : 'Monitoring off'} size="md" variant="ghost"
                  onPress={() => run(m.model, () => adminApi.monitorSetModel(m.model, { enabled: !m.monitoring_enabled }))} />
              </View>
              <View style={s.chips}>
                {MONITOR_INTERVALS.map((i) => (
                  <Chip key={i} label={intervalText(i)} selected={m.interval_s === i}
                    onPress={() => run(m.model, () => adminApi.monitorSetModel(m.model, { interval_s: i }))} />
                ))}
              </View>
            </Card>
          ))}
        </>
      )}
    </ScrollView>
  );
}

const s = StyleSheet.create({
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 6 },
});
