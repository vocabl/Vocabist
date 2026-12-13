import React, { useState } from 'react';
import { Alert, View, StyleSheet } from 'react-native';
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
import { MONITOR_INTERVALS, healthLabel, healthTone, intervalText, isProblem, msText, schedulerText, stateErrorText } from '@/src/utils/aiAdmin';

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
      setError(e instanceof ApiError ? stateErrorText(e.status, e.message, e.detail) : 'The request failed.');
    } finally {
      setBusy(null);
    }
  };

  const toneColor = (s: string) => {
    const t = healthTone(s);
    return t === 'ok' ? c.success : t === 'warn' ? c.warning : t === 'bad' ? c.error : c.muted;
  };
  const problems = (d?.models ?? []).filter((m) => m.monitoring_enabled && isProblem(m.status));
  const sch = d?.scheduler;
  const switchable = sch?.policy === 'admin';
  const togglePinger = () => {
    if (!d || !sch) return;
    const on = !sch.enabled;
    const monitored = d.models.filter((m) => m.monitoring_enabled).length;
    Alert.alert(on ? 'Turn the Auto-Pinger on?' : 'Turn the Auto-Pinger off?',
      on ? `One server instance (the holder of the scheduler lease) will check the ${monitored} monitored models on their intervals, `
        + `with a minimal request each, up to ${d.token_budget.default_daily_tokens.toLocaleString('en-GB')} tokens a day. `
        + 'Retired models are never checked, and failing models are checked less and less often.'
        : 'Scheduled checks stop within a few seconds. "Check now" keeps working.',
      [{ text: 'Cancel', style: 'cancel' },
        { text: on ? 'Turn on' : 'Turn off', onPress: () => { void run('__pinger', () => adminApi.monitorSetGlobal({ scheduler_enabled: on })); } }]);
  };
  const nextIn = (sec?: number | null) => (sec === null || sec === undefined ? '—' : sec < 90 ? `${sec} s` : `${Math.round(sec / 60)} min`);

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="AI Model Health" subtitle="Availability checks (a minimal request per model)" />
      {q.isLoading || !d ? <Loading /> : (
        <>
          {problems.length ? (
            <InlineNotice message={`Unavailable or failing: ${problems.map((m) => m.display_name).join(', ')}`} testID="health-alert" />
          ) : null}
          {error ? <InlineNotice message={error} testID="health-error" /> : null}
          <AppText weight="medium" size={15} style={styles.sectionTitle}>Auto-Pinger</AppText>
          <Card padded style={{ gap: 6 }} testID="auto-pinger">
            <KeyValue k="Automatic checks" v={schedulerText(sch)} color={sch?.enabled ? (sch.active || sch.leader?.holder ? c.success : c.warning) : c.muted} />
            <KeyValue k="Decided by" v={sch?.policy === 'admin' ? 'This switch (default off)' : sch?.policy === 'on' ? 'Server setting (always on)' : 'Server setting (forbidden)'} />
            <KeyValue k="Scheduler leader" v={sch?.leader?.holder ? `${sch.leader.holder}${sch.leader.is_this_instance ? ' (this instance)' : ''}` : 'None'} />
            {sch?.explanation ? <AppText size={12} color={c.muted} testID="pinger-explanation">{sch.explanation}</AppText> : null}
            {sch?.refused_reason ? <AppText size={12} color={c.error}>{sch.refused_reason}</AppText> : null}
            {switchable ? (
              <View style={s.chips}>
                <Button label={sch?.enabled ? 'Turn Auto-Pinger off' : 'Turn Auto-Pinger on'} size="md" variant={sch?.enabled ? 'secondary' : 'primary'}
                  loading={busy === '__pinger'} onPress={togglePinger} testID="pinger-toggle" />
              </View>
            ) : (
              <AppText size={11} color={c.muted}>The server setting AI_MONITOR_SCHEDULER decides; change it on the host to use this switch.</AppText>
            )}
          </Card>
          <Card padded style={{ gap: 6 }}>
            <KeyValue k="Scheduled checks" v={d.settings.enabled ? 'Not paused' : 'All paused'} />
            <KeyValue k="Default interval" v={intervalText(d.settings.default_interval_s)} />
            <View style={s.chips}>
              <Button label={d.settings.enabled ? 'Pause all checks' : 'Resume checks'} size="md" variant="secondary"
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
              <KeyValue k="Last result" v={m.consecutive_failures ? `${m.error_category ?? 'failed'}${m.http_status ? ` (HTTP ${m.http_status})` : ''}` : m.last_checked ? 'OK' : '—'}
                color={m.consecutive_failures ? c.error : undefined} />
              <KeyValue k="Next check" v={m.monitoring_enabled && sch?.enabled ? nextIn(m.next_check_in_s) : 'Not scheduled'} />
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
