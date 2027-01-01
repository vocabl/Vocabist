import React, { useState } from 'react';
import { View, Pressable, Alert } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import {
  pathActions, pathProgressLabel, STAGE_ICON, stageStateLabel, timeLeftLabel, type LearningPath,
} from '@/src/utils/paths';

type IconName = React.ComponentProps<typeof Icon>['name'];

export default function PathScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useQuery({ queryKey: ['path', id], queryFn: () => api<{ path: LearningPath }>(`/paths/${id}`) });
  const [busy, setBusy] = useState(false);
  // progress is derived on the server from your answers: refresh when coming back from a session
  const { refetch } = q;
  useFocusEffect(React.useCallback(() => { refetch(); }, [refetch]));

  const change = async (status: 'active' | 'paused' | 'abandoned') => {
    setBusy(true);
    try {
      await api(`/paths/${id}/status`, { method: 'POST', body: { status } });
      qc.invalidateQueries({ queryKey: ['paths'] });
      qc.invalidateQueries({ queryKey: ['home-next'] });
      await q.refetch();
    } catch (e) {
      toast.show(e instanceof ApiError ? e.message : 'Could not update the path', 'error');
    } finally { setBusy(false); }
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/paths' as Href))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="path-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  if (q.isLoading) return <Screen testID="path-screen">{back}<Skeleton height={160} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="path-screen">{back}
        <EmptyState icon="cloud-off-outline" title="Could not load this path"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="path-error" />
      </Screen>
    );
  }
  const p = q.data?.path;
  if (!p) {
    return (
      <Screen testID="path-screen">{back}
        <EmptyState icon="alert-circle-outline" title="Path not found" description="It may belong to another account."
          action={{ label: 'All paths', onPress: () => router.replace('/paths' as Href) }} testID="path-error" />
      </Screen>
    );
  }
  const time = timeLeftLabel(p);
  const live = p.status === 'active' || p.status === 'paused';

  return (
    <Screen testID="path-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {back}
      <AppText variant="overline" color={colors.onSurfaceTertiary}>{p.goal_name}</AppText>
      <AppText variant="display" accessibilityRole="header">{p.title}</AppText>
      <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 6, lineHeight: 22 }}>{p.description}</AppText>
      <View style={styles.meta}>
        {p.level ? <CefrBadge level={p.level} small /> : null}
        <AppText variant="caption" color={colors.muted}>
          {p.status === 'completed' ? 'Completed' : p.status === 'abandoned' ? 'Stopped' : p.status === 'paused' ? 'Paused' : 'Active'}
        </AppText>
        {time && live ? <AppText variant="caption" color={colors.muted}>{time}</AppText> : null}
      </View>
      <ProgressBar value={p.progress.percent / 100} style={{ marginTop: 12 }} accessibilityLabel={pathProgressLabel(p)} testID="path-progress" />
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>{pathProgressLabel(p)}</AppText>

      {p.status === 'active' && p.next_activity?.href ? (
        <Button label={`Continue: ${p.next_activity.title}`} icon="play" style={{ marginTop: 16 }}
          onPress={() => router.push(p.next_activity!.href as Href)} testID="path-continue" />
      ) : p.status === 'paused' ? (
        <Button label="Resume this path" style={{ marginTop: 16 }} loading={busy} onPress={() => change('active')} testID="path-resume" />
      ) : null}
      {p.review_due > 0 && live ? (
        <AppText variant="caption" color={colors.onWarningSoft} style={{ marginTop: 8 }} testID="path-review-due">
          {`${p.review_due} ${p.review_due === 1 ? 'word from this path is' : 'words from this path are'} due for review in Smart Review.`}
        </AppText>
      ) : null}

      {p.personalization.length ? (
        <View style={styles.section} testID="path-why">
          <SectionHeader title="Why this path fits you" />
          {p.personalization.map((x) => <AppText key={x} variant="body" color={colors.onSurfaceTertiary}>{`• ${x}`}</AppText>)}
        </View>
      ) : null}

      <View style={styles.section}>
        <SectionHeader title="Stages" subtitle="A stage is done when your answers show it, not when you tap through." />
        <View style={{ gap: 10 }}>
          {p.stages.map((s, i) => {
            const isNow = s.state === 'current';
            const done = s.state === 'done';
            const off = s.state === 'unavailable';
            const open = !off && s.href && p.status === 'active';
            return (
              <Pressable key={s.key} disabled={!open} onPress={() => open && router.push(s.href as Href)}
                style={[styles.stage, isNow && { borderColor: colors.brand }, off && { opacity: 0.55 }]}
                accessibilityRole={open ? 'button' : undefined}
                accessibilityLabel={`Stage ${i + 1}: ${s.title}. ${stageStateLabel(s.state)}. ${s.done_items} of ${s.total_items}.`}
                testID={`stage-${s.key}`}>
                <View style={[styles.stageIcon, { backgroundColor: done ? colors.successSoft : isNow ? colors.brandTertiary : colors.neutralSoft }]}>
                  <Icon name={(done ? 'check' : STAGE_ICON[s.kind]) as IconName} size={18}
                    color={done ? colors.success : isNow ? colors.brand : colors.onSurfaceTertiary} />
                </View>
                <View style={{ flex: 1, gap: 2 }}>
                  <AppText variant="bodyStrong">{s.title}{s.ref_title ? `: ${s.ref_title}` : ''}</AppText>
                  <AppText variant="caption" color={colors.muted}>{s.why}</AppText>
                  <AppText variant="caption" color={isNow ? colors.brand : colors.muted}>
                    {off ? 'No longer available' : `${stageStateLabel(s.state)} · ${s.done_items}/${s.total_items}`}
                  </AppText>
                </View>
              </Pressable>
            );
          })}
        </View>
      </View>

      {p.words.length ? (
        <View style={styles.section} testID="path-words">
          <SectionHeader title="Words in this path" />
          <View style={styles.words}>
            {p.words.map((w) => (
              <Pressable key={w.id} onPress={() => router.push(`/word/${w.id}` as Href)} style={styles.word}
                accessibilityRole="link" accessibilityLabel={`${w.headword}, ${w.state_label}`}>
                <AppText variant="label">{w.headword}</AppText>
                <AppText variant="caption" color={colors.muted}>{w.state_label}</AppText>
              </Pressable>
            ))}
          </View>
        </View>
      ) : null}

      {pathActions(p.status).length ? (
        <View style={[styles.section, { flexDirection: 'row', gap: 16 }]}>
          {pathActions(p.status).filter((a) => !(p.status === 'paused' && a.status === 'active')).map((a) => (
            <Pressable
              key={a.status}
              onPress={() => {
                if (a.destructive) {
                  Alert.alert(
                    'Stop this path?',
                    'Stopped paths cannot be resumed. Your word progress and Smart Review schedule will be kept.',
                    [
                      { text: 'Cancel', style: 'cancel' },
                      { text: a.label, style: 'destructive', onPress: () => { void change(a.status); } },
                    ],
                  );
                } else {
                  void change(a.status);
                }
              }}
              disabled={busy}
              hitSlop={8}
              accessibilityRole="button"
              testID={`path-${a.status}`}
              style={{ minHeight: 40, justifyContent: 'center' }}
            >
              <AppText variant="label" color={a.destructive ? colors.error : colors.brand}>{a.label}</AppText>
            </Pressable>
          ))}
        </View>
      ) : null}
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 12 }}>
        Pausing or stopping a path never removes what you have learned. Smart Review keeps every word.
      </AppText>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  meta: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, marginTop: 10, flexWrap: 'wrap' },
  section: { marginTop: t.spacing.xl, gap: 8 },
  stage: { flexDirection: 'row', gap: t.spacing.md, padding: t.spacing.md, borderRadius: t.radius.md, borderWidth: 1,
    borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary, alignItems: 'flex-start' },
  stageIcon: { width: 36, height: 36, borderRadius: t.radius.sm, alignItems: 'center', justifyContent: 'center' },
  words: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  word: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary, minHeight: 44 },
}));
