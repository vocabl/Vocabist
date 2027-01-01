import React, { useMemo, useState } from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { InlineNotice } from '@/src/components/InlineNotice';
import { EmptyState } from '@/src/components/EmptyState';
import { api, ApiError } from '@/src/api/client';
import { newRequestId } from '@/src/utils/serverSession';
import { goalOptions, pathProgressLabel, type LearningPath, type PathSummary } from '@/src/utils/paths';

type PathsResponse = {
  available: boolean; paths: PathSummary[]; active_id: string | null;
  goals: { goal: string; name: string }[]; your_goals?: string[];
};

export default function PathsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['paths'], queryFn: () => api<PathsResponse>('/paths') });
  const [goal, setGoal] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const options = useMemo(() => goalOptions(q.data?.goals ?? [], q.data?.your_goals ?? []), [q.data]);
  const chosen = goal ?? options.find((o) => o.yours)?.goal ?? null;

  const create = async () => {
    if (!chosen || creating) return;
    // One id per attempt: a retry after a network error returns the same path, never a second one.
    const rid = requestId ?? newRequestId();
    setRequestId(rid);
    setCreating(true);
    setError(null);
    try {
      const r = await api<{ path: LearningPath }>('/paths', { method: 'POST', body: { goal: chosen, request_id: rid }, timeoutMs: 40000 });
      setRequestId(null);
      qc.invalidateQueries({ queryKey: ['paths'] });
      qc.invalidateQueries({ queryKey: ['home-next'] });
      router.push(`/paths/${r.path.id}` as Href);
    } catch (e) {
      if (e instanceof ApiError && !e.network) setRequestId(null);
      setError(e instanceof ApiError && e.network ? "You're offline. Try again; it will not create a second path." :
        e instanceof Error ? e.message : 'Could not create the path.');
    } finally { setCreating(false); }
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/home'))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="paths-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );

  if (q.isLoading) return <Screen testID="paths-screen">{back}<Skeleton height={120} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="paths-screen">{back}
        <ScreenHeader title="Learning paths" />
        <EmptyState icon="cloud-off-outline" title="Could not load learning paths"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="paths-error" />
      </Screen>
    );
  }
  const data = q.data;
  if (!data || !data.available) {
    return (
      <Screen testID="paths-screen">{back}
        <ScreenHeader title="Learning paths" />
        <InlineNotice tone="info" icon="information-outline"
          message="Learning paths will appear here after the next server update." testID="paths-unavailable" />
      </Screen>
    );
  }
  const current = data.paths.filter((p) => p.status === 'active' || p.status === 'paused');
  const finished = data.paths.filter((p) => p.status === 'completed' || p.status === 'abandoned');

  return (
    <Screen testID="paths-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {back}
      <ScreenHeader title="Learning paths" subtitle="A step-by-step plan for one goal, built from what you already know." />

      {current.length ? (
        <View style={styles.section}>
          <SectionHeader title="Your paths" />
          <View style={{ gap: 10 }}>
            {current.map((p) => (
              <Pressable key={p.id} onPress={() => router.push(`/paths/${p.id}` as Href)} style={styles.card}
                accessibilityRole="button" accessibilityLabel={`${p.title}, ${p.status}, ${pathProgressLabel(p)}`} testID={`path-${p.id}`}>
                <View style={styles.cardHead}>
                  <AppText variant="bodyStrong" style={{ flex: 1 }}>{p.title}</AppText>
                  <AppText variant="caption" color={p.status === 'active' ? colors.brand : colors.muted}>
                    {p.status === 'active' ? 'Active' : 'Paused'}
                  </AppText>
                </View>
                <ProgressBar value={p.progress.percent / 100} accessibilityLabel={pathProgressLabel(p)} />
                <AppText variant="caption" color={colors.muted}>
                  {pathProgressLabel(p)}{p.next_activity ? ` · Next: ${p.next_activity.title}` : ''}
                </AppText>
              </Pressable>
            ))}
          </View>
        </View>
      ) : null}

      <View style={styles.section} testID="paths-create">
        <SectionHeader title={current.length ? 'Start another path' : 'Choose a goal'}
          subtitle="Your words and progress stay the same whichever path you follow." />
        <View style={styles.chips}>
          {options.map((o) => (
            <Chip key={o.goal} label={o.yours ? `${o.name} ★` : o.name} selected={chosen === o.goal}
              onPress={() => { setGoal(o.goal); setRequestId(null); }} testID={`goal-${o.goal}`}
              accessibilityLabel={`${o.name}${o.yours ? ', one of your goals' : ''}`} />
          ))}
        </View>
        {options.some((o) => o.yours) ? (
          <AppText variant="caption" color={colors.muted}>★ one of your goals (change them in Preferences)</AppText>
        ) : null}
        {error ? <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite">{error}</AppText> : null}
        <Button label={current.length ? 'Create and switch to this path' : 'Create my path'} onPress={create}
          loading={creating} disabled={!chosen} testID="paths-create-button" style={{ marginTop: 8 }} />
        {current.some((p) => p.status === 'active') ? (
          <AppText variant="caption" color={colors.muted}>Your current active path will be paused, not deleted.</AppText>
        ) : null}
      </View>

      {finished.length ? (
        <View style={styles.section}>
          <SectionHeader title="Finished" />
          <View style={{ gap: 10 }}>
            {finished.map((p) => (
              <ListRow key={p.id} title={p.title} icon={p.status === 'completed' ? 'check-circle-outline' : 'pause-circle-outline'}
                tone={p.status === 'completed' ? 'success' : 'neutral'}
                subtitle={p.status === 'completed' ? 'Completed' : 'Stopped. Your word progress was kept.'}
                onPress={() => router.push(`/paths/${p.id}` as Href)} testID={`path-${p.id}`} />
            ))}
          </View>
        </View>
      ) : null}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  section: { marginTop: t.spacing.xl, gap: 10 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg, gap: 8 },
  cardHead: { flexDirection: 'row', alignItems: 'center', gap: 8 },
}));
