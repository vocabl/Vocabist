import React from 'react';
import { clientClock, clockQuery } from '@/src/utils/dailyPlan';
import { goalA11yLabel, goalLabel, goalProgress, homeSummaryKey, type GoalSummary } from '@/src/utils/dailyGoal';
import { useLocalDay } from '@/src/hooks/useLocalDay';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { useAuth } from '@/src/auth/AuthContext';
import { useEntitlement } from '@/src/hooks/useEntitlement';
import { useIsAdmin } from '@/src/api/admin';
import { api } from '@/src/api/client';
import { legal } from '@/src/legal';
import { freePlanLine } from '@/src/utils/plans';
import { isCefrLevel, LEVEL_NAMES } from '@/src/utils/cefr';
import { settingsDestinations } from '@/src/utils/settings';
import { appearanceLabel } from '@/src/utils/appearance';
import { DayMetrics } from '@/src/components/learning/DayMetrics';

type ProfileData = {
  user: { user_id: string; email?: string; name?: string; picture?: string | null; created_at?: string };
  profile: { daily_minutes?: number; level?: string | null; reason?: string | null; exam_slug?: string | null };
};
type Summary = GoalSummary & {
  totals: { words_learned: number; words_mastered: number; streak: number; longest_streak: number };
};

/**
 * Profile: an overview (who you are, your level, streak, words learned, today's goal and plan)
 * and the Settings destinations. Every setting lives in exactly one destination.
 */
export default function Profile() {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const router = useRouter();
  const { user } = useAuth();
  const ent = useEntitlement();
  const { isAdmin } = useIsAdmin();
  const { fmt, prefs } = usePreferences();
  const go = (href: string) => router.push(href as Href);

  const profQ = useQuery({ queryKey: ['profile'], queryFn: () => api<ProfileData>('/profile') });
  const day = useLocalDay();
  const sumQ = useQuery({ queryKey: homeSummaryKey(clientClock(), day), queryFn: () => api<Summary>(`/home/summary?${clockQuery()}`) });

  const prof = profQ.data?.profile;
  const s = sumQ.data;
  const goal = s ? goalProgress(s) : null;
  const name = profQ.data?.user.name || user?.name || '';
  const joined = profQ.data?.user.created_at ? new Date(profQ.data.user.created_at) : null;
  const storedLevel = prof?.level;
  const level = isCefrLevel(storedLevel) ? storedLevel : null;
  const planName = ent.isPro ? 'Vocabist Pro' : 'Vocabist Free';
  const destinations = settingsDestinations({ planLine: planName, supportEmail: legal.supportEmail, appearanceLine: appearanceLabel(prefs.appearance) });
  const heroFg = scheme === 'dark' ? colors.onSurface : colors.onBrand;
  const heroSub = scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.74)';

  return (
    <Screen testID="profile-screen" refreshing={profQ.isRefetching || sumQ.isRefetching}
      onRefresh={() => { profQ.refetch(); sumQ.refetch(); ent.refresh(); }}>
      <ScreenHeader title="Profile" />

      {/* Identity */}
      <View style={styles.identity} testID="profile-identity">
        <View style={styles.avatarRing}>
          <Avatar name={name} picture={user?.picture} size={64} onPress={() => go('/settings/photo')}
            accessibilityLabel="Change your profile photo" testID="profile-avatar" />
        </View>
        <View style={{ flex: 1 }}>
          <AppText variant="editorial" testID="profile-name">{name || 'Add your name'}</AppText>
          {user?.email ? <AppText variant="caption" color={colors.muted}>{user.email}</AppText> : null}
          {joined && !isNaN(joined.getTime()) ? (
            <AppText variant="caption" color={colors.muted}>Learning since {fmt.longDate(joined, { month: 'long', year: 'numeric' })}</AppText>
          ) : null}
        </View>
      </View>

      {/* Learning overview: Midnight Navy learner dashboard */}
      <View style={styles.card} testID="profile-overview">
        {profQ.isLoading || sumQ.isLoading ? (
          <Skeleton height={150} rounded={12} />
        ) : (
          <>
            <View style={styles.stats}>
              <Stat value={level ?? '–'} label={level ? 'level' : 'level not set'} fg={heroFg} sub={heroSub}
                a11y={level ? `Level ${level}, ${LEVEL_NAMES[level]}` : 'Level not set'} testID="profile-level" />
              <Stat value={s ? String(s.totals.streak) : '–'} label="day streak" fg={s && s.totals.streak > 0 ? colors.accent : heroFg} sub={heroSub}
                testID="profile-streak" />
              <Stat value={s ? String(s.totals.words_learned) : '–'} label="words learned in total" fg={heroFg} sub={heroSub}
                testID="profile-words-learned" />
            </View>
            {goal ? (
              <View style={styles.innerTray} testID="profile-today">
                <AppText variant="bodyStrong">{goal.complete ? "Today's goal is done" : goalLabel(goal)}</AppText>
                <ProgressBar value={goal.fraction} color={goal.complete ? colors.success : colors.accent} style={{ marginTop: 8 }} accessibilityLabel={goalA11yLabel(goal)} />
                <View style={{ marginTop: 10 }}><DayMetrics today={s!.today} testID="profile-day-metrics" /></View>
              </View>
            ) : sumQ.isError ? (
              <InlineNotice style={{ marginTop: 12 }} message="Progress is unavailable right now." action={{ label: 'Retry', onPress: () => sumQ.refetch() }} />
            ) : null}
            <View style={styles.planRow} testID="profile-plan">
              <AppText variant="bodyStrong" color={heroFg}>{planName}</AppText>
              {ent.limits ? <AppText variant="caption" color={heroSub} style={{ marginTop: 2 }}>{freePlanLine(ent.limits)}</AppText> : null}
              {ent.isPro && ent.data?.source === 'mock' ? <AppText variant="caption" color={heroSub}>Preview subscription (no payment taken).</AppText> : null}
            </View>
          </>
        )}
      </View>
      <ListRow testID="profile-progress" icon="chart-line" title="Your progress"
        subtitle="Words learned, recall, levels and topics" onPress={() => go('/progress')} style={{ marginTop: 14 }} />

      {/* Settings: one destination per kind of setting */}
      <View style={styles.section} testID="profile-settings">
        <SectionHeader title="Settings" />
        <View style={{ gap: 10 }}>
          {destinations.map((d) => (
            <ListRow key={d.id} testID={d.testID} icon={d.icon as React.ComponentProps<typeof ListRow>['icon']} tone="neutral"
              title={d.title} subtitle={d.subtitle} onPress={() => go(d.href)} />
          ))}
        </View>
      </View>

      {isAdmin ? (
        <ListRow icon="shield-crown-outline" tone="neutral" title="Admin" subtitle="Content and AI settings"
          onPress={() => go('/admin')} style={{ marginTop: 20 }} testID="admin-entry" />
      ) : null}
    </Screen>
  );
}

function Stat({ value, label, a11y, fg, sub, testID }: { value: string; label: string; a11y?: string; fg: string; sub: string; testID?: string }) {
  return (
    <View style={{ flex: 1 }} testID={testID} accessible accessibilityLabel={a11y ?? `${value} ${label}`}>
      <AppText variant="title" color={fg}>{value}</AppText>
      <AppText variant="caption" color={sub}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  identity: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.lg },
  avatarRing: {
    borderRadius: t.radius.pill,
    borderWidth: 1.5,
    borderColor: t.colors.accent,
    padding: 2,
    flexShrink: 0,
  },
  section: { marginTop: t.layout.sectionGap },
  card: {
    marginTop: t.spacing.xl,
    backgroundColor: t.scheme === 'dark' ? t.colors.surfaceSecondary : t.colors.brand,
    borderRadius: t.radius.lg,
    padding: t.spacing.xl,
    ...t.shadow.md,
  },
  stats: { flexDirection: 'row', gap: t.spacing.md },
  innerTray: {
    marginTop: t.spacing.lg,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md,
    padding: t.spacing.md,
  },
  planRow: {
    borderTopWidth: 1,
    borderTopColor: 'rgba(248,244,234,0.14)',
    marginTop: t.spacing.lg,
    paddingTop: t.spacing.md,
  },
}));
