import React, { useCallback, useEffect, useRef, useState } from 'react';
import { homeRecommendation, pathProgressLabel, RECOMMENDATION_ICON, recommendationTone, type HomeNext } from '@/src/utils/paths';
import { View, Pressable } from 'react-native';
import { useFocusEffect, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { Chip } from '@/src/components/Chip';
import { EmptyState } from '@/src/components/EmptyState';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { DailyGoalCard } from '@/src/components/learning/DailyGoalCard';
import { WeeklyActivity, type ActivityDay } from '@/src/components/learning/WeeklyActivity';
import { CollectionTile, type Collection } from '@/src/components/learning/CollectionTile';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import { tabHref } from '@/src/navigation';
import { loadResume, resumeHref, type ResumeState } from '@/src/utils/resume';
import { continueHref, continueSubtitle, pickContinue, type ActiveSessionResponse } from '@/src/utils/serverSession';
import { sourceMeta } from '@/src/utils/practiceSession';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { SETUP_DISMISSED_KEY } from '@/src/i18n/preferences';
import { storage } from '@/src/utils/storage';
import { clockQuery, nextLine, planPath, planQueryKey, primaryPlanAction, streakLine, type DailyPlan } from '@/src/utils/dailyPlan';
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

const LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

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
  const { colors } = useTheme();
  const router = useRouter();
  const { user } = useAuth();
  const go = (href: string) => router.push(href as Href);
  const { fmt, t, needsRegionalSetup } = usePreferences();
  const todayLabel = () => fmt.longDate(new Date());
  // Existing users: a light, dismissible check of country / English / time zone.
  const [setupDismissed, setSetupDismissed] = useState(true);
  useEffect(() => {
    storage.getItem(SETUP_DISMISSED_KEY).then((v) => setSetupDismissed(v === '1')).catch(() => setSetupDismissed(false));
  }, []);

  const tzOffset = new Date().getTimezoneOffset();
  const summaryQ = useQuery({
    queryKey: ['home-summary', tzOffset],
    queryFn: () => api<Summary>(`/home/summary?${clockQuery()}`),
  });
  const missionQ = useQuery({ queryKey: ['mission'], queryFn: () => api<Mission>(`/mission?${clockQuery()}`) });
  // Today's plan (stable for the day). If it can't load, the card falls back to summary + mission.
  const planQ = useQuery({ queryKey: planQueryKey(), queryFn: () => api<DailyPlan>(planPath()) });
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

  const refreshing = summaryQ.isRefetching || missionQ.isRefetching || planQ.isRefetching;
  const onRefresh = () => {
    summaryQ.refetch(); missionQ.refetch(); planQ.refetch(); topicsQ.refetch(); examsQ.refetch(); activeQ.refetch(); nextQ.refetch();
    loadResume(user?.user_id).then(setResume);
  };

  const s = summaryQ.data;
  const m = missionQ.data;
  const plan = planQ.data;
  const firstName = (user?.name || '').trim().split(/\s+/)[0];
  const topics = (topicsQ.data?.topics ?? []).filter((t) => t.word_count > 0).sort((a, b) => b.word_count - a.word_count);
  const activeExam = examsQ.data?.exams?.find((e) => e.active);

  const header = (
    <View style={styles.header}>
      <View style={{ flex: 1 }}>
        <AppText variant="caption" color={colors.muted}>{todayLabel()}</AppText>
        <AppText variant="title" accessibilityRole="header" numberOfLines={2} style={{ marginTop: 2 }} testID="home-greeting">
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
  );

  // Nothing reachable at all: one clear offline state instead of a wall of errors.
  const allFailed = summaryQ.isError && missionQ.isError && planQ.isError && topicsQ.isError;
  if (allFailed && !s && !m && !plan) {
    const offline = isNetwork(summaryQ.error) || isNetwork(missionQ.error);
    return (
      <Screen refreshing={refreshing} onRefresh={onRefresh} testID="home-screen">
        {header}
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
  const missionLeft = m ? m.review_count + m.new_count : 0;
  const done = s?.goal.done ?? 0;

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
  const resumeTitle = (r: { source: string; ref?: string | null }) => {
    switch (r.source) {
      case 'topic': return topics.find((t) => t.slug === r.ref)?.name ?? 'Topic practice';
      case 'exam': return `${examsQ.data?.exams.find((e) => e.slug === r.ref)?.name ?? 'Exam'} practice`;
      default: return sourceMeta(r.source, r.ref ?? undefined).title;
    }
  };

  return (
    <Screen refreshing={refreshing} onRefresh={onRefresh} testID="home-screen">
      {header}

      {/* B. Daily learning */}
      {planQ.isLoading || summaryQ.isLoading ? (
        <Skeleton height={300} rounded={20} />
      ) : plan && s ? (
        (() => {
          const action = primaryPlanAction(plan);
          return (
            <DailyGoalCard
              testID="today-mission-card"
              done={plan.done_items}
              target={plan.total_items}
              unit="steps"
              completeTitle="Today's plan is done"
              newToday={s.today.new_words}
              reviewsToday={s.today.reviews}
              remaining={null}
              nextText={plan.completed ? 'Come back tomorrow for your next plan.' : plan.total_items ? nextLine(plan) : "Nothing planned today."}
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
          testID="today-mission-card"
          done={done}
          target={s.goal.target}
          newToday={s.today.new_words}
          reviewsToday={s.today.reviews}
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

      {/* C. Continue learning */}
      {cont?.kind === 'server' ? (
        <View style={styles.section}>
          <SectionHeader title="Continue learning" />
          <ListRow
            testID="resume-session-card"
            icon="play"
            title={resumeTitle(cont.session)}
            subtitle={continueSubtitle(cont.session)}
            accessibilityHint="Continues at your next unanswered question"
            onPress={() => go(continueHref(cont.session))}
          />
        </View>
      ) : cont?.kind === 'device' ? (
        <View style={styles.section}>
          <SectionHeader title="Continue learning" />
          <ListRow
            testID="resume-session-card"
            icon="play"
            title={resumeTitle(cont.resume)}
            subtitle={`${cont.resume.answered} of ${cont.resume.total} answered · ${timeAgo(cont.resume.updatedAt)} · saved on this device`}
            accessibilityHint="Continues at your next unanswered question"
            onPress={() => go(resumeHref(cont.resume))}
          />
        </View>
      ) : m?.continue_word && !isNew ? (
        <View style={styles.section}>
          <SectionHeader title="Continue learning" />
          <ListRow
            testID="continue-word-card"
            icon="book-open-variant"
            eyebrow="Last word you studied"
            title={m.continue_word.headword}
            subtitle={m.continue_word.simple_definition}
            onPress={() => go(`/word/${m.continue_word!.id}`)}
          />
        </View>
      ) : null}

      {/* D. Reviews due */}
      {s && !isNew ? (
        <View style={styles.section}>
          <SectionHeader title="Reviews waiting" />
          {s.reviews.due > 0 ? (
            <ListRow
              testID="reviews-due-card"
              icon={s.reviews.overdue > 0 ? 'clock-alert-outline' : 'clock-outline'}
              tone={s.reviews.overdue > 0 ? 'warning' : 'brand'}
              title={`${s.reviews.due} ${s.reviews.due === 1 ? 'word is' : 'words are'} ready to review`}
              subtitle={
                s.reviews.overdue > 0
                  ? `${s.reviews.overdue} overdue. Reviewing these first helps them stick.`
                  : 'A quick review now keeps them fresh.'
              }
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
            />
          )}
        </View>
      ) : null}

      {/* D2. Today's recommendation and learning path (secondary rows: the plan card stays the one primary action) */}
      {rec ? (
        <View style={styles.section} testID="home-recommendation">
          <SectionHeader title="Recommended for you" />
          <ListRow
            testID={`home-rec-${rec.kind}`}
            icon={RECOMMENDATION_ICON[rec.kind] as React.ComponentProps<typeof ListRow>['icon']}
            tone={recommendationTone(rec.kind)}
            title={rec.title}
            subtitle={rec.reason}
            onPress={rec.href ? () => go(rec.href!) : undefined}
          />
        </View>
      ) : null}

      {nextQ.data?.path ? (
        <View style={styles.section} testID="home-path">
          <SectionHeader title="Your learning path" action={{ label: 'Open', onPress: () => go(`/paths/${nextQ.data!.path!.id}`), testID: 'home-path-open' }} />
          <ListRow
            testID="home-path-next"
            icon="map-marker-path"
            eyebrow={nextQ.data.path.title}
            title={nextQ.data.path.next_activity ? `Next: ${nextQ.data.path.next_activity.title}` : 'All stages done'}
            subtitle={pathProgressLabel(nextQ.data.path)}
            onPress={() => go(nextQ.data!.path!.next_activity?.href ?? `/paths/${nextQ.data!.path!.id}`)}
          />
        </View>
      ) : s && !isNew && nextQ.data ? (
        <View style={styles.section}>
          <ListRow testID="home-path-start" icon="map-marker-path" tone="neutral" title="Follow a learning path"
            subtitle="A step-by-step plan for your goal, from the words you already know" onPress={() => go('/paths')} />
        </View>
      ) : null}

      {nextQ.data?.reading ? (
        <View style={styles.section} testID="home-reading">
          <ListRow testID="home-read-next" icon="newspaper-variant-outline" tone="neutral"
            eyebrow="Read next" title={nextQ.data.reading.title}
            subtitle={`${nextQ.data.reading.level} · ${nextQ.data.reading.minutes} min · ${nextQ.data.reading.reasons[0] ?? ''}`}
            onPress={() => go(`/read/${nextQ.data!.reading!.id}`)} />
        </View>
      ) : null}

      {/* E. Explore vocabulary */}
      <View style={styles.section}>
        <SectionHeader
          title="Explore vocabulary"
          action={{ label: 'See all', onPress: () => router.push(tabHref('discover')), testID: 'home-see-all-topics' }}
        />
        {topicsQ.isLoading ? (
          <View style={{ flexDirection: 'row', gap: 12 }}>
            <Skeleton width={164} height={168} rounded={20} />
            <Skeleton width={164} height={168} rounded={20} />
          </View>
        ) : topicsQ.isError ? (
          <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
        ) : topics.length ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            style={styles.rail}
            contentContainerStyle={styles.railContent}
            testID="home-topics-rail"
          >
            {topics.slice(0, 8).map((t) => (
              <CollectionTile key={t.slug} item={t} onPress={() => go(`/topic/${t.slug}`)} testID={`home-topic-${t.slug}`} />
            ))}
          </ScrollView>
        ) : (
          <AppText variant="caption" color={colors.muted}>New topics are on the way.</AppText>
        )}

        <AppText variant="label" color={colors.onSurfaceTertiary} style={{ marginTop: 20, marginBottom: 10 }}>Browse by level</AppText>
        <View style={styles.levels}>
          {LEVELS.map((l) => (
            <Chip
              key={l}
              label={l}
              accessibilityLabel={`Browse ${l} level words`}
              onPress={() => go(`/(tabs)/discover?level=${l}&t=${Date.now()}`)}
              testID={`home-level-${l}`}
            />
          ))}
        </View>

        {activeExam ? (
          <ListRow
            style={{ marginTop: 16 }}
            testID="active-exam-card"
            icon="school-outline"
            eyebrow="Your exam"
            title={`${activeExam.name} vocabulary`}
            subtitle={`${activeExam.word_count} key words`}
            onPress={() => go(`/exam/${activeExam.slug}`)}
          />
        ) : null}
      </View>

      {/* F. Your progress */}
      <View style={styles.section}>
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
            days={s.week.days}
            caption={`Active ${s.week.active_days} of the last 7 days${s.totals.streak > 1 ? ` · ${s.totals.streak}-day streak` : ''}`}
            stats={[
              { value: String(s.week.words_learned), label: 'New words this week' },
              { value: s.week.accuracy == null ? '–' : `${s.week.accuracy}%`, label: 'Answer accuracy' },
              { value: String(s.totals.words_mastered), label: "Words you've mastered" },
            ]}
          />
        )}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  header: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, marginBottom: t.spacing.xl },
  section: { marginTop: t.layout.sectionGap },
  rail: { marginHorizontal: -t.layout.screenPadding },
  railContent: { paddingHorizontal: t.layout.screenPadding, gap: t.spacing.md },
  levels: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
}));
