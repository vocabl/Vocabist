import React, { useCallback, useEffect, useRef, useState } from 'react';
import { homeRecommendation, pathProgressLabel, RECOMMENDATION_ICON, recommendationTone, type HomeNext } from '@/src/utils/paths';
import { View, Pressable, RefreshControl } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { useFocusEffect, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { EmptyState } from '@/src/components/EmptyState';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { ContinueCard } from '@/src/components/learning/ContinueCard';
import { DailyGoalCard } from '@/src/components/learning/DailyGoalCard';
import { HomeActionBento, HomeBentoCard } from '@/src/components/learning/HomeActionBento';
import { StreakPill } from '@/src/components/learning/StreakPill';
import { WeeklyActivity, type ActivityDay } from '@/src/components/learning/WeeklyActivity';
import { CollectionTile, type Collection, type CollectionSurface } from '@/src/components/learning/CollectionTile';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import { tabHref } from '@/src/navigation';
import { loadResume, resumeHref, type ResumeState } from '@/src/utils/resume';
import { continueHref, continueSubtitle, pickContinue, type ActiveSessionResponse } from '@/src/utils/serverSession';
import { sourceMeta } from '@/src/utils/practiceSession';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { SETUP_DISMISSED_KEY } from '@/src/i18n/preferences';
import { storage } from '@/src/utils/storage';
import { clientClock, clockQuery, nextLine, planPath, planQueryKey, primaryPlanAction, streakLine, type DailyPlan } from '@/src/utils/dailyPlan';
import { goalNote, goalProgress, homeSummaryKey, isStale, pickContinuation, planNote } from '@/src/utils/dailyGoal';
import { useLocalDay } from '@/src/hooks/useLocalDay';
import { ScrollView } from '@/src/components/Scrollable';

type Mission = {
  total_words: number; review_count: number; new_count: number; estimated_minutes: number;
  streak: number; daily_minutes: number;
  continue_word: { id: string; headword: string; simple_definition: string; cefr?: string } | null;
};

type Summary = {
  date: string;
  is_new_student: boolean;
  activity_available: boolean;
  goal: { target: number; done: number; daily_minutes: number };
  today: { words_practiced: number; new_words: number; reviews: number; answered: number; correct: number };
  reviews: { due: number; overdue: number };
  week: { days: ActivityDay[]; answered: number; correct: number; accuracy: number | null; words_learned: number; active_days: number };
  totals: { words_learned: number; words_mastered: number; streak: number; longest_streak: number };
};

type Exam = { slug: string; name: string; word_count: number; active?: boolean };

/** Home shows a small Discover selection; the full catalogue is in Discover. */
const HOME_TOPICS = 5;
const HOME_TOPIC_WIDTH = 148;
const HOME_TOPIC_GAP = 10;
const TOPIC_SURFACES: readonly CollectionSurface[] = ['navy', 'sand', 'gold', 'sand', 'navy'];

function greeting(d = new Date()) {
  const h = d.getHours();
  if (h < 12) return 'Good morning';
  if (h < 18) return 'Good afternoon';
  return 'Good evening';
}



function timeAgo(ms: number) {
  const mins = Math.round((Date.now() - ms) / 60000);
  if (mins < 2) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  return `${h} hour${h === 1 ? '' : 's'} ago`;
}

const isNetwork = (e: unknown) => e instanceof ApiError && e.network;

export default function Home() {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const reducedMotion = useReducedMotion();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { user } = useAuth();
  const go = (href: string) => router.push(href as Href);
  const { fmt, t, needsRegionalSetup } = usePreferences();
  const todayLabel = () => fmt.longDate(new Date());
  const enter = (step: number) => (reducedMotion ? undefined : FadeInDown.duration(280).delay(step * 45));
  // Existing users: a light, dismissible check of country / English / time zone.
  const [setupDismissed, setSetupDismissed] = useState(true);
  useEffect(() => {
    storage.getItem(SETUP_DISMISSED_KEY).then((v) => setSetupDismissed(v === '1')).catch(() => setSetupDismissed(false));
  }, []);

  // Keys carry the local day, so the first render after midnight (or after returning to the
  // app on a new day) fetches the new day instead of showing yesterday's numbers.
  const day = useLocalDay();
  const summaryQ = useQuery({
    queryKey: homeSummaryKey(clientClock(), day),
    queryFn: () => api<Summary>(`/home/summary?${clockQuery()}`),
  });
  const missionQ = useQuery({ queryKey: ['mission', day], queryFn: () => api<Mission>(`/mission?${clockQuery()}`) });
  // Today's plan (stable for the day). If it can't load, the card falls back to summary + mission.
  const planQ = useQuery({ queryKey: [...planQueryKey(), day], queryFn: () => api<DailyPlan>(planPath()) });
  const topicsQ = useQuery({
    queryKey: ['topics'],
    queryFn: () => api<{ topics: Collection[] }>('/topics'),
    staleTime: 10 * 60_000,
  });
  const examsQ = useQuery({ queryKey: ['exams'], queryFn: () => api<{ exams: Exam[] }>('/exams'), staleTime: 10 * 60_000 });
  // Learning intelligence: one recommendation from real evidence, the active path, one article.
  const nextQ = useQuery({ queryKey: ['home-next'], queryFn: () => api<HomeNext>('/home/next') });

  // Unfinished session: the one stored on the server (any device) wins; the copy saved
  // on this device is only used when the server cannot be reached. Re-read on focus.
  const activeQ = useQuery({
    queryKey: ['active-session'],
    queryFn: () => api<ActiveSessionResponse>('/practice/sessions/active'),
  });
  const [resume, setResume] = useState<ResumeState | null>(null);
  const firstFocus = useRef(true);
  useFocusEffect(
    useCallback(() => {
      loadResume(user?.user_id).then(setResume);
      if (firstFocus.current) {
        firstFocus.current = false;
        return;
      }
      // Returning from a session: show the latest numbers.
      activeQ.refetch();
      summaryQ.refetch();
      missionQ.refetch();
      planQ.refetch();
      nextQ.refetch();
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [user?.user_id]),
  );

  // A response cached on an earlier day (the server's day is behind the device's): refresh it.
  const staleSummary = isStale(summaryQ.data, day);
  useEffect(() => {
    if (staleSummary && !summaryQ.isFetching) summaryQ.refetch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [staleSummary]);

  const refreshing = summaryQ.isRefetching || missionQ.isRefetching || planQ.isRefetching;
  const onRefresh = () => {
    summaryQ.refetch(); missionQ.refetch(); planQ.refetch(); topicsQ.refetch(); examsQ.refetch(); activeQ.refetch(); nextQ.refetch();
    loadResume(user?.user_id).then(setResume);
  };

  const s = summaryQ.data;
  const m = missionQ.data;
  const plan = planQ.data;
  const streakCount = s?.totals.streak ?? m?.streak ?? 0;
  const goalComplete = !!s && goalProgress(s).complete;
  const firstName = (user?.name || '').trim().split(/\s+/)[0];
  const topics = (topicsQ.data?.topics ?? []).filter((t) => t.word_count > 0).sort((a, b) => b.word_count - a.word_count);

  const heroFg = scheme === 'dark' ? colors.onSurface : colors.onBrand;
  const heroMuted = scheme === 'dark' ? colors.muted : 'rgba(248,244,234,0.72)';

  const heroHeader = (
    <View style={styles.header}>
      <View style={styles.headerCopy}>
        <AppText variant="overline" color={heroMuted} style={styles.dateLabel} numberOfLines={1}>
          {todayLabel()}
        </AppText>
        <AppText variant="display" color={heroFg} accessibilityRole="header" numberOfLines={2} style={styles.greeting} testID="home-greeting">
          {firstName ? `${greeting()}, ${firstName}` : greeting()}
        </AppText>
        <View style={{ marginTop: 8 }}>
          <StreakPill streak={streakCount} pulse={goalComplete} />
        </View>
      </View>
      <View style={styles.avatarRing}>
        <Avatar
          name={user?.name}
          picture={user?.picture}
          onPress={() => router.push(tabHref('profile'))}
          testID="home-avatar"
          accessibilityLabel="Open your profile"
        />
      </View>
    </View>
  );

  // Nothing reachable at all: one clear offline state instead of a wall of errors.
  const allFailed = summaryQ.isError && missionQ.isError && planQ.isError && topicsQ.isError;
  if (allFailed && !s && !m && !plan) {
    const offline = isNetwork(summaryQ.error) || isNetwork(missionQ.error);
    return (
      <Screen refreshing={refreshing} onRefresh={onRefresh} testID="home-screen">
        <View style={styles.offlineHeader}>
          <View style={styles.headerCopy}>
            <AppText variant="overline" color={colors.muted}>{todayLabel()}</AppText>
            <AppText variant="display" accessibilityRole="header" numberOfLines={2} testID="home-greeting">
              {firstName ? `${greeting()}, ${firstName}` : greeting()}
            </AppText>
          </View>
          <Avatar
            name={user?.name}
            picture={user?.picture}
            onPress={() => router.push(tabHref('profile'))}
            testID="home-avatar"
            accessibilityLabel="Open your profile"
          />
        </View>
        <EmptyState
          testID="home-offline"
          icon={offline ? 'wifi-off' : 'alert-circle-outline'}
          title={offline ? "You're offline" : "Couldn't load your learning"}
          description={
            offline
              ? "Vocabist can't reach the server. Check your connection, then try again. Your progress is safe."
              : 'Something went wrong on our side. Please try again in a moment.'
          }
          action={{ label: 'Try again', onPress: onRefresh, testID: 'home-retry' }}
        />
      </Screen>
    );
  }

  const isNew = !!s?.is_new_student;
  const rec = homeRecommendation(nextQ.data);
  const path = nextQ.data?.path ?? null;
  const reading = nextQ.data?.reading ?? null;
  const missionLeft = m ? m.review_count + m.new_count : 0;
  const done = s?.goal.done ?? 0;
  const goal = s ? goalProgress(s) : null;

  const primary = (() => {
    if (m && missionLeft > 0) {
      return {
        label: isNew ? 'Start your first session' : done > 0 ? 'Continue learning' : "Start today's session",
        onPress: () => go('/session?source=mission'),
        testID: 'start-mission-button',
      };
    }
    return { label: 'Practise more words', onPress: () => router.push(tabHref('practice')), testID: 'practise-more-button' };
  })();
  const secondary = m && missionLeft > 0
    ? { label: "See today's words", onPress: () => go('/mission'), testID: 'see-plan-button' }
    : { label: 'Explore new words', onPress: () => router.push(tabHref('discover')), testID: 'explore-button' };

  const cont = pickContinue(activeQ.data, activeQ.isError, resume);
  // C. One continuation, most relevant first: unfinished session, path step, last word.
  const continuation = pickContinuation({
    sessionHref: cont?.kind === 'server' ? continueHref(cont.session) : cont?.kind === 'device' ? resumeHref(cont.resume) : null,
    pathHref: path?.next_activity ? path.next_activity.href ?? `/paths/${path.id}` : null,
    wordHref: m?.continue_word && !isNew ? `/word/${m.continue_word.id}` : null,
  });
  const resumeTitle = (r: { source: string; ref?: string | null }) => {
    switch (r.source) {
      case 'topic': return topics.find((t) => t.slug === r.ref)?.name ?? 'Topic practice';
      case 'exam': return `${examsQ.data?.exams.find((e) => e.slug === r.ref)?.name ?? 'Exam'} practice`;
      default: return sourceMeta(r.source, r.ref ?? undefined).title;
    }
  };

  return (
    <ScrollView
      testID="home-screen"
      style={styles.root}
      contentContainerStyle={styles.scrollContent}
      showsVerticalScrollIndicator={false}
      keyboardShouldPersistTaps="handled"
      refreshControl={
        <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.accent} colors={[colors.brand]} />
      }
    >
      {/* Full-bleed Midnight Navy Editorial Hero (Concept A) */}
      <View style={[styles.navyHero, { paddingTop: insets.top + 14 }]}>
        <View style={styles.heroInner}>
          {heroHeader}

          {/* B. Daily learning */}
          {planQ.isLoading || summaryQ.isLoading ? (
            <Skeleton height={300} rounded={20} />
          ) : plan && s ? (
            (() => {
              const action = primaryPlanAction(plan);
              const g = goalProgress(s);
              return (
                <DailyGoalCard
                  hero
                  testID="today-mission-card"
                  done={g.done}
                  target={g.target}
                  note={goalNote(g, s)}
                  today={s.today}
                  remaining={null}
                  nextText={planNote(plan) ?? nextLine(plan)}
                  streakText={streakLine(plan)}
                  primaryAction={action.href
                    ? { label: action.label, onPress: () => go(action.href!), testID: 'start-plan-button' }
                    : { label: 'Practise more words', onPress: () => router.push(tabHref('practice')), testID: 'practise-more-button' }}
                  secondaryAction={{ label: "See today's plan", onPress: () => go('/plan'), testID: 'see-plan-button' }}
                />
              );
            })()
          ) : summaryQ.isLoading || (missionQ.isLoading && !s) ? (
            <Skeleton height={300} rounded={20} />
          ) : s ? (
            <DailyGoalCard
              hero
              testID="today-mission-card"
              done={goal!.done}
              target={goal!.target}
              note={goalNote(goal!, s)}
              today={s.today}
              remaining={m ? { reviews: m.review_count, newWords: m.new_count, minutes: m.estimated_minutes } : null}
              primaryAction={primary}
              secondaryAction={secondary}
            />
          ) : (
            // Summary failed but the plan is available: still let the student start.
            <View style={{ gap: 12 }}>
              <InlineNotice
                testID="summary-error"
                message={isNetwork(summaryQ.error) ? "Can't load today's progress while offline." : "Couldn't load today's progress."}
                action={{ label: 'Retry', onPress: () => summaryQ.refetch() }}
              />
              {m ? (
                <ListRow
                  testID="today-mission-card"
                  icon="play-circle-outline"
                  eyebrow="Your daily learning"
                  title={missionLeft > 0 ? `${missionLeft} words in today's plan` : "Nothing left in today's plan"}
                  subtitle={missionLeft > 0 ? `${m.review_count} to review · ${m.new_count} new` : 'Practise or explore new words'}
                  onPress={primary.onPress}
                />
              ) : null}
            </View>
          )}
        </View>
      </View>

      <View style={styles.body}>

      {needsRegionalSetup && !setupDismissed ? (
        <View style={styles.section} testID="regional-setup-card">
          <ListRow
            icon="earth"
            eyebrow={t('setup.title')}
            title={t('setup.body')}
            onPress={() => go('/preferences?setup=1')}
            accessibilityHint={t('setup.cta')}
          />
          <Pressable onPress={() => { setSetupDismissed(true); storage.setItem(SETUP_DISMISSED_KEY, '1').catch(() => {}); }}
            accessibilityRole="button" testID="regional-setup-dismiss" style={{ alignSelf: 'flex-end', paddingVertical: 8 }}>
            <AppText variant="caption" color={colors.muted}>{t('setup.dismiss')}</AppText>
          </Pressable>
        </View>
      ) : null}

      {/* C. Continue learning: the single most relevant continuation */}
      {continuation ? (
        <Animated.View entering={enter(1)} style={styles.section} testID="home-continue">
          <SectionHeader title="Continue learning" />
          {cont?.kind === 'server' ? (
            <ContinueCard
              testID="resume-session-card"
              icon="play"
              tone="brand"
              eyebrow="Active session"
              title={resumeTitle(cont.session)}
              subtitle={continueSubtitle(cont.session)}
              progress={{ done: cont.session.answered_count, total: cont.session.total }}
              actionLabel="Resume"
              accessibilityHint="Continues at your next unanswered question"
              onPress={() => go(continueHref(cont.session))}
            />
          ) : cont?.kind === 'device' ? (
            <ContinueCard
              testID="resume-session-card"
              icon="play"
              tone="brand"
              eyebrow="Saved on this device"
              title={resumeTitle(cont.resume)}
              subtitle={`${cont.resume.answered} of ${cont.resume.total} answered · ${timeAgo(cont.resume.updatedAt)}`}
              progress={{ done: cont.resume.answered, total: cont.resume.total }}
              actionLabel="Resume"
              accessibilityHint="Continues at your next unanswered question"
              onPress={() => go(resumeHref(cont.resume))}
            />
          ) : continuation.kind === 'path' && path?.next_activity ? (
            <ContinueCard
              testID="home-path-next"
              icon="map-marker-path"
              tone="brand"
              eyebrow={path.title}
              title={`Next: ${path.next_activity.title}`}
              subtitle={pathProgressLabel(path)}
              progress={path.progress.total > 0 ? { done: path.progress.done, total: path.progress.total } : null}
              actionLabel="Continue"
              onPress={() => go(continuation.href)}
            />
          ) : m?.continue_word ? (
            <ContinueCard
              testID="continue-word-card"
              icon="book-open-variant"
              tone="accent"
              eyebrow="Last word you studied"
              title={m.continue_word.headword}
              subtitle={m.continue_word.simple_definition}
              onPress={() => go(continuation.href)}
            />
          ) : null}
        </Animated.View>
      ) : null}

      {/* D & E. Reviews waiting and one recommended activity */}
      {(() => {
        const hasReviewsDue = !!(s && !isNew && s.reviews.due > 0);
        const reviewsNode = s && !isNew ? (
          hasReviewsDue ? (
            <HomeBentoCard
              testID="reviews-due-card"
              icon={s.reviews.overdue > 0 ? 'clock-alert-outline' : 'clock-outline'}
              tone={s.reviews.overdue > 0 ? 'warning' : 'brand'}
              surface="gold"
              emphasized={s.reviews.overdue > 0}
              eyebrow={s.reviews.overdue > 0 ? 'Overdue' : 'Reviews due'}
              metric={String(s.reviews.due)}
              title={s.reviews.due === 1 ? 'word ready' : 'words ready'}
              subtitle={
                s.reviews.overdue > 0
                  ? `${s.reviews.overdue} overdue`
                  : 'Keep them fresh'
              }
              actionLabel="Review"
              onPress={() => go('/review')}
              accessibilityHint="Opens your review"
            />
          ) : (
            <ListRow
              testID="reviews-empty"
              icon="check-circle-outline"
              tone="success"
              title="No reviews waiting"
              subtitle="Words you learn come back here when it's time to review them."
              style={styles.caughtUpRow}
            />
          )
        ) : null;

        const recommendationNode = rec || reading || (!path && s && !isNew && nextQ.data) ? (
          <>
            {rec ? (
              <View testID="home-recommendation" style={{ flexGrow: 1 }}>
                <HomeBentoCard
                  testID={`home-rec-${rec.kind}`}
                  icon={RECOMMENDATION_ICON[rec.kind] as React.ComponentProps<typeof HomeBentoCard>['icon']}
                  tone={recommendationTone(rec.kind) === 'warning' ? 'warning' : 'accent'}
                  surface="sand"
                  eyebrow="Recommended"
                  title={rec.title}
                  subtitle={rec.reason}
                  actionLabel={rec.href ? 'Start' : undefined}
                  onPress={rec.href ? () => go(rec.href!) : undefined}
                />
              </View>
            ) : reading ? (
              <View testID="home-recommendation" style={{ flexGrow: 1 }}>
                <HomeBentoCard
                  testID="home-read-next"
                  icon="newspaper-variant-outline"
                  tone="accent"
                  surface="sand"
                  eyebrow="Read next"
                  title={reading.title}
                  subtitle={`${reading.level} · ${reading.minutes} min`}
                  actionLabel="Read"
                  onPress={() => go(`/read/${reading.id}`)}
                />
              </View>
            ) : !path && s && !isNew && nextQ.data ? (
              <View testID="home-recommendation" style={{ flexGrow: 1 }}>
                <HomeBentoCard
                  testID="home-path-start"
                  icon="map-marker-path"
                  tone="accent"
                  surface="sand"
                  eyebrow="Recommended"
                  title="Follow a learning path"
                  subtitle="Step-by-step for your goal"
                  actionLabel="Paths"
                  onPress={() => go('/paths')}
                />
              </View>
            ) : null}
          </>
        ) : null;

        if (!reviewsNode && !recommendationNode) return null;

        return (
          <Animated.View entering={enter(2)} style={styles.section}>
            <SectionHeader
              title={hasReviewsDue && recommendationNode ? 'Focus next' : hasReviewsDue ? 'Reviews waiting' : 'Recommended for you'}
            />
            <HomeActionBento
              reviews={reviewsNode}
              recommendation={recommendationNode}
              sideBySide={hasReviewsDue}
            />
          </Animated.View>
        );
      })()}

      {/* F. A small Discover selection (levels and exams live in Discover) */}
      <Animated.View entering={enter(3)} style={styles.section}>
        <SectionHeader
          title="Explore vocabulary"
          action={{ label: 'See all', onPress: () => router.push(tabHref('discover')), testID: 'home-see-all-topics' }}
        />
        {topicsQ.isLoading ? (
          <View style={{ flexDirection: 'row', gap: HOME_TOPIC_GAP }}>
            <Skeleton width={HOME_TOPIC_WIDTH} height={152} rounded={20} />
            <Skeleton width={HOME_TOPIC_WIDTH} height={152} rounded={20} />
          </View>
        ) : topicsQ.isError ? (
          <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
        ) : topics.length ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            snapToInterval={HOME_TOPIC_WIDTH + HOME_TOPIC_GAP}
            decelerationRate="fast"
            style={styles.rail}
            contentContainerStyle={styles.railContent}
            testID="home-topics-rail"
          >
            {topics.slice(0, HOME_TOPICS).map((t, idx) => (
              <CollectionTile
                key={t.slug}
                item={t}
                width={HOME_TOPIC_WIDTH}
                surface={TOPIC_SURFACES[idx % TOPIC_SURFACES.length]}
                onPress={() => go(`/topic/${t.slug}`)}
                testID={`home-topic-${t.slug}`}
              />
            ))}
          </ScrollView>
        ) : (
          <AppText variant="caption" color={colors.muted}>New topics are on the way.</AppText>
        )}
      </Animated.View>

      {/* G. This week (details in Progress) */}
      <Animated.View entering={enter(4)} style={[styles.section, styles.weekDivider]}>
        <SectionHeader
          title="Your progress"
          action={isNew ? undefined : { label: 'See all', onPress: () => go('/progress'), testID: 'home-progress-details' }}
        />
        {summaryQ.isLoading ? (
          <Skeleton height={190} rounded={20} />
        ) : !s ? (
          <InlineNotice message="Progress is unavailable right now." action={{ label: 'Retry', onPress: () => summaryQ.refetch() }} />
        ) : isNew ? (
          <ListRow
            testID="progress-empty"
            icon="chart-bar"
            tone="neutral"
            title="Your week will show up here"
            subtitle="After your first session you'll see daily activity, accuracy and words you've mastered."
          />
        ) : !s.activity_available ? (
          <InlineNotice
            tone="info"
            message={`Weekly activity is unavailable right now. Words you've mastered: ${s.totals.words_mastered}.`}
            action={{ label: 'Retry', onPress: () => summaryQ.refetch() }}
          />
        ) : (
          <WeeklyActivity
            testID="weekly-activity"
            variant="editorial"
            days={s.week.days}
            caption={`Active ${s.week.active_days} of the last 7 days${s.totals.streak > 1 ? ` · ${s.totals.streak}-day streak` : ''}`}
            stats={[
              { value: String(s.week.words_learned), label: 'New words this week' },
              { value: s.week.accuracy == null ? '–' : `${s.week.accuracy}%`, label: 'Answer accuracy' },
              { value: String(s.totals.words_mastered), label: "Words you've mastered" },
            ]}
          />
        )}
      </Animated.View>
      </View>
    </ScrollView>
  );
}

const useStyles = makeStyles((t) => ({
  root: {
    flex: 1,
    backgroundColor: t.colors.surface,
  },
  scrollContent: {
    paddingBottom: t.spacing.xxl,
  },
  navyHero: {
    backgroundColor: t.scheme === 'dark' ? t.colors.surfaceSecondary : t.colors.brand,
    borderBottomLeftRadius: 28,
    borderBottomRightRadius: 28,
    paddingBottom: t.spacing.xl,
    paddingHorizontal: t.layout.screenPadding,
    ...t.shadow.md,
  },
  heroInner: {
    width: '100%',
    maxWidth: t.layout.maxContentWidth,
    alignSelf: 'center',
  },
  body: {
    paddingHorizontal: t.layout.screenPadding,
    width: '100%',
    maxWidth: t.layout.maxContentWidth,
    alignSelf: 'center',
  },
  offlineHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    marginBottom: t.spacing.xl,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.md,
    marginBottom: t.spacing.lg,
  },
  headerCopy: {
    flex: 1,
    minWidth: 0,
  },
  dateLabel: {
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  greeting: {
    marginTop: 4,
  },
  avatarRing: {
    borderRadius: t.radius.pill,
    borderWidth: 1.5,
    borderColor: t.colors.accent,
    padding: 2,
    flexShrink: 0,
  },
  section: { marginTop: t.spacing.xl },
  weekDivider: {
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
    paddingTop: t.spacing.lg,
  },
  caughtUpRow: {
    backgroundColor: t.colors.successSoft,
    borderColor: t.colors.success,
  },
  rail: { marginHorizontal: -t.layout.screenPadding },
  railContent: { paddingHorizontal: t.layout.screenPadding, gap: HOME_TOPIC_GAP, paddingBottom: 4 },
}));
