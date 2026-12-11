import React from 'react';
import { Linking, Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { adminApi } from '@/src/api/admin';
import { AdminHeader, KeyValue, Loading, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import { benchmarkLine, msText } from '@/src/utils/aiAdmin';

/** The latest completed benchmark (run, date and per-model results), read from the committed evidence. Read-only. */
export default function AdminBenchmark() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-benchmark'], queryFn: adminApi.benchmark });
  const d = q.data;
  const run = d?.run.main_run ?? null;
  const rows = d ? Object.entries(d.models)
    .filter(([, m]) => m.headline && m.headline.value !== null)
    .sort(([, a], [, b]) => (a.kind ?? '').localeCompare(b.kind ?? '') || (b.headline?.value ?? 0) - (a.headline?.value ?? 0)) : [];

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Benchmark" subtitle="Latest completed model benchmark" />
      {q.isLoading ? <Loading /> : q.isError || !d ? (
        <AppText size={13} color={c.error} testID="benchmark-error">Could not load the benchmark. Pull to retry.</AppText>
      ) : (
        <>
          <Card padded style={{ gap: 2 }} testID="benchmark-run">
            <KeyValue k="Run" v={run ? run.id : '—'} />
            <KeyValue k="Date" v={run ? run.date : '—'} />
            <KeyValue k="Provider calls" v={run?.calls ?? '—'} />
            <KeyValue k="Commit" v={run ? run.commit.slice(0, 7) : '—'} />
            {run ? (
              <Pressable onPress={() => { void Linking.openURL(run.url); }} hitSlop={8} accessibilityRole="link" style={{ marginTop: 6 }}>
                <AppText size={12} weight="medium" color={c.brand}>Open the run on GitHub</AppText>
              </Pressable>
            ) : null}
          </Card>
          {rows.map(([id, m]) => (
            <Card key={id} padded style={{ gap: 4 }} testID={`benchmark-${id}`}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <AppText weight="semibold" size={14} style={{ flex: 1 }}>{m.label ?? id}</AppText>
                {m.kind ? <Tag label={m.kind} /> : null}
              </View>
              <AppText size={11} color={c.muted}>{id}</AppText>
              <AppText size={12}>{benchmarkLine(m.headline, run?.date)}</AppText>
              <AppText size={12} color={c.muted}>{`Median latency: ${msText(m.latency_ms?.median)} · endpoint ${m.availability?.status ?? 'unknown'}`}</AppText>
            </Card>
          ))}
          {d.run.notes.map((n) => <AppText key={n} size={11} color={c.muted}>{n}</AppText>)}
        </>
      )}
    </ScrollView>
  );
}
