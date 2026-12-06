import React from 'react';
import { View, Pressable } from 'react-native';
import { useFocusEffect, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { Screen } from '@/src/components/Screen';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { InlineNotice } from '@/src/components/InlineNotice';
import { api, ApiError } from '@/src/api/client';
import { tabHref } from '@/src/navigation';
import {
  activitySessionHref, backlogLine, deferredLine, plural, planPath, planQueryKey, primaryPlanAction, streakLine,
  type ActivityKind, type DailyPlan, type PlanActivity,
} from '@/src/utils/dailyPlan';

const ICON: Record<ActivityKind, React.ComponentProps<typeof Icon>['name']> = {
  review: 'history',
  weak: 'arm-flex-outline',
  new: 'sprout-outline',
  context: 'text-box-outline',
  recall: 'head-lightbulb-outline',
};

/** Today's plan: what to do, in order, with progress. Each activity opens its session directly. */
export default function PlanScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const q = useQuery({ queryKey: planQueryKey(), queryFn: () => api<DailyPlan>(planPath()) });
  const first = React.useRef(true);
  useFocusEffect(
    React.useCallback(() => {
      if (first.current) {
        first.current = false;
        return;
      }
      q.refetch();
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []),
  );

  const back = (
    <Pressable testID="plan-back" onPress={() => (router.canGoBack() ? router.back() : router.replace(tabHref('home')))}
               hitSlop={10} accessibilityRole="button" accessibilityLabel="Back" style={styles.back}>
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );

  if (q.isLoading) {
    return (
      <Screen testID="plan-screen">
        {back}
        <Skeleton width={180} height={28} />
        <Skeleton height={120} rounded={20} style={{ marginTop: 16 }} />
        <Skeleton height={72} rounded={16} style={{ marginTop: 12 }} />
        <Skeleton height={72} rounded={16} style={{ marginTop: 8 }} />
      </Screen>
    );
  }

  if (q.isError || !q.data) {
    const offline = q.error instanceof ApiError && q.error.network;
    return (
      <Screen testID="plan-screen">
        {back}
        <EmptyState
          testID="plan-error"
          icon={offline ? 'wifi-off' : 'alert-circle-outline'}
          title={offline ? "You're offline" : "Couldn't load today's plan"}
          description={offline ? 'Check your connection, then try again. Your progress is safe.' : 'Please try again in a moment.'}
          action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'plan-retry' }}
        />
      </Screen>
    );
  }

  const plan = q.data;
  const main = primaryPlanAction(plan);
  const open = (href: string) => router.push(href as Href);

  return (
    <Screen testID="plan-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {back}
      <AppText variant="overline" color={colors.brand}>Today's plan</AppText>
      <AppText variant="display" accessibilityRole="header" style={{ marginTop: 2 }}>
        {plan.completed ? 'All done for today' : plan.total_items ? `${plan.done_items} of ${plan.total_items} done` : 'Nothing planned'}
      </AppText>
      {plan.total_items ? (
        <>
          <ProgressBar
            value={plan.total_items ? plan.done_items / plan.total_items : 0}
            style={{ marginTop: 12 }}
            accessibilityLabel={`${plan.done_items} of ${plan.total_items} done today`}
            testID="plan-progress"
          />
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
            {plan.completed
              ? plan.accuracy != null ? `${plan.accuracy}% correct today.` : 'Come back tomorrow for your next plan.'
              : `About ${Math.max(1, plan.minutes_left)} min left`}
          </AppText>
        </>
      ) : null}

      {main.href ? (
        <Button testID="plan-primary" label={main.label} onPress={() => open(main.href!)} style={{ marginTop: 20 }} />
      ) : null}

      {deferredLine(plan) ? (
        <InlineNotice tone="info" icon="calendar-arrow-right" message={deferredLine(plan)!} style={{ marginTop: 16 }} testID="plan-deferred" />
      ) : null}
      {backlogLine(plan) ? (
        <InlineNotice tone="info" icon="calendar-clock" message={backlogLine(plan)!} style={{ marginTop: 16 }} testID="plan-backlog" />
      ) : null}

      {plan.activities.length ? (
        <View style={styles.section}>
          <SectionHeader title="Activities" />
          <View style={{ gap: 8 }}>
            {plan.activities.map((a) => (
              <ActivityRow key={a.id} activity={a} onPress={a.completed ? undefined : () => open(activitySessionHref(a.id))} />
            ))}
          </View>
        </View>
      ) : (
        <EmptyState
          compact
          testID="plan-empty"
          icon="compass-outline"
          title="No words planned today"
          description="You've used today's new words and nothing is due. Explore a topic or practise saved words."
          action={{ label: 'Explore words', onPress: () => router.push(tabHref('discover')), testID: 'plan-explore' }}
        />
      )}

      <View style={styles.section}>
        <SectionHeader title="Consistency" />
        <View style={styles.card} testID="plan-consistency">
          <View style={styles.weekRow} accessibilityLabel={`${plan.week.qualified_days} of the last ${plan.week.of} days counted`}>
            {plan.week.days.map((d) => (
              <View key={d.date} style={[styles.dot, d.qualified ? { backgroundColor: colors.brand } : null]} />
            ))}
          </View>
          <AppText variant="bodyStrong" style={{ marginTop: 12 }}>
            {plural(plan.week.qualified_days, 'day')} of the last {plan.week.of}
          </AppText>
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{streakLine(plan)}</AppText>
          <View style={styles.statsRow}>
            <Stat value={String(plan.streak.current)} label="day streak" />
            <Stat value={String(plan.streak.longest)} label="longest" />
            <Stat value={String(plan.mastery.mastered)} label="mastered" />
          </View>
          {plan.next_milestone ? (
            <View style={{ marginTop: 16 }} testID="plan-milestone">
              <AppText variant="caption" color={colors.onSurfaceTertiary}>
                Next milestone: {plan.next_milestone.title} · {plan.next_milestone.value} of {plan.next_milestone.goal}
              </AppText>
              <ProgressBar value={plan.next_milestone.progress / 100} height={6} style={{ marginTop: 6 }} />
            </View>
          ) : null}
        </View>
      </View>
    </Screen>
  );
}

function ActivityRow({ activity: a, onPress }: { activity: PlanActivity; onPress?: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const left = a.total - a.done;
  return (
    <Pressable
      testID={`plan-activity-${a.id}`}
      onPress={onPress}
      disabled={!onPress}
      accessibilityRole="button"
      accessibilityState={{ disabled: !onPress }}
      accessibilityLabel={`${a.title}. ${a.completed ? 'Done' : `${left} left, about ${Math.max(1, a.estimated_minutes_left)} minutes`}`}
      style={({ pressed }) => [styles.row, pressed && onPress ? { opacity: 0.7 } : null]}
    >
      <View style={[styles.rowIcon, a.completed ? { backgroundColor: colors.brand } : null]}>
        <Icon name={a.completed ? 'check' : ICON[a.kind]} size={20} color={a.completed ? colors.onBrand : colors.brand} />
      </View>
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong" color={a.completed ? colors.muted : colors.onSurface}>{a.title}</AppText>
        <AppText variant="caption" color={colors.muted} numberOfLines={1}>
          {a.completed ? `Done · ${plural(a.total, 'word')}` : `${a.done} of ${a.total} · about ${Math.max(1, a.estimated_minutes_left)} min`}
        </AppText>
      </View>
      {onPress ? <Icon name="chevron-right" size={22} color={colors.muted} /> : null}
    </Pressable>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <AppText variant="heading">{value}</AppText>
      <AppText variant="caption" color={colors.muted}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 40, height: 40, justifyContent: 'center', marginLeft: -t.spacing.sm, marginBottom: t.spacing.sm },
  section: { marginTop: t.spacing.xxl },
  card: {
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg, borderWidth: 1,
    borderColor: t.colors.border, padding: t.spacing.lg,
  },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, padding: t.spacing.md,
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
  },
  rowIcon: {
    width: 40, height: 40, borderRadius: 12, backgroundColor: t.colors.brandTertiary,
    alignItems: 'center', justifyContent: 'center',
  },
  weekRow: { flexDirection: 'row', gap: 8 },
  dot: { width: 14, height: 14, borderRadius: 7, backgroundColor: t.colors.surfaceTertiary },
  statsRow: { flexDirection: 'row', marginTop: t.spacing.lg },
}));
