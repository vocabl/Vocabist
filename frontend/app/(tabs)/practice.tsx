import React, { useCallback, useState } from 'react';
import { clockQuery } from '@/src/utils/dailyPlan';
import { View, Pressable } from 'react-native';
import { useFocusEffect, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { useAuth } from '@/src/auth/AuthContext';
import { api } from '@/src/api/client';
import { loadResume, resumeHref, type ResumeState } from '@/src/utils/resume';
import { continueHref, continueSubtitle, pickContinue, type ActiveSessionResponse } from '@/src/utils/serverSession';
import { sourceMeta } from '@/src/utils/practiceSession';
import { reviewMeta, type ReviewCounts } from '@/src/utils/learning';
import { RECOMMENDATION_ICON, recommendationTone, type Recommendation } from '@/src/utils/paths';

type Topic = { slug: string; name: string; icon: string; word_count: number };
type Overview = {
  new_available: number;
  // learning_due / maintenance_* / estimates come from Smart Review; older APIs omit them
  reviews: ReviewCounts;
  weak_count: number; saved_count: number; practised_count: number;
};
type Summary = { goal: { target: number; done: number }; today: { answered: number; new_words: number; reviews: number } };

const LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

export default function Practice() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const { user } = useAuth();
  const go = (href: string) => router.push(href as Href);

  const tz = new Date().getTimezoneOffset();
  const overviewQ = useQuery({ queryKey: ['practice-overview'], queryFn: () => api<Overview>(`/practice/overview?${clockQuery()}`) });
  const summaryQ = useQuery({ queryKey: ['home-summary', tz], queryFn: () => api<Summary>(`/home/summary?${clockQuery()}`) });
  const topicsQ = useQuery({ queryKey: ['topics'], queryFn: () => api<{ topics: Topic[] }>('/topics'), staleTime: 10 * 60_000 });
  const recsQ = useQuery({ queryKey: ['practice-recommendations'],
    queryFn: () => api<{ recommendations: Recommendation[] }>('/practice/recommendations') });

  // The session stored on the server wins; this device's copy only when it cannot be reached.
  const activeQ = useQuery({
    queryKey: ['active-session'],
    queryFn: () => api<ActiveSessionResponse>('/practice/sessions/active'),
  });
  const [resume, setResume] = useState<ResumeState | null>(null);
  const [showTopics, setShowTopics] = useState(false);
  const [showMore, setShowMore] = useState(false);
  useFocusEffect(useCallback(() => {
    loadResume(user?.user_id).then(setResume);
    activeQ.refetch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.user_id]));
  const cont = pickContinue(activeQ.data, activeQ.isError, resume);

  const ov = overviewQ.data;
  const sm = summaryQ.data;
  const topics = (topicsQ.data?.topics ?? []).filter((t) => t.word_count > 0).sort((a, b) => b.word_count - a.word_count);
  const refresh = () => { overviewQ.refetch(); summaryQ.refetch(); topicsQ.refetch(); activeQ.refetch(); loadResume(user?.user_id).then(setResume); };

  return (
    <Screen testID="practice-screen" refreshing={overviewQ.isRefetching} onRefresh={refresh}>
      <ScreenHeader title="Practice" subtitle="Build stronger vocabulary through practice." />

      {/* B. Daily learning */}
      {overviewQ.isLoading || summaryQ.isLoading ? (
        <Skeleton height={150} rounded={20} />
      ) : !ov ? (
        <InlineNotice message="Couldn't load your practice overview." action={{ label: 'Retry', onPress: refresh }} />
      ) : (
        <View style={styles.daily} testID="practice-daily">
          <AppText variant="overline" color={colors.brand}>Today</AppText>
          {sm ? (
            <>
              <AppText variant="heading" style={{ marginTop: 4 }}>
                {sm.goal.done >= sm.goal.target ? "Today's goal is done" : `${sm.goal.done} of ${sm.goal.target} words practised`}
              </AppText>
              <ProgressBar value={sm.goal.target ? sm.goal.done / sm.goal.target : 0} style={{ marginTop: 10 }}
                accessibilityLabel={`${sm.goal.done} of ${sm.goal.target} words practised today`} />
            </>
          ) : null}
          <View style={styles.dailyStats}>
            <DailyStat value={ov.new_available} label="new words ready" />
            <DailyStat value={ov.reviews.due} label={ov.reviews.due === 1 ? 'review due' : 'reviews due'} warn={ov.reviews.overdue > 0} />
            <DailyStat value={sm?.today.answered ?? 0} label="answers today" />
          </View>
        </View>
      )}

      {/* C. Continue */}
      {cont?.kind === 'server' ? (
        <View style={styles.section}>
          <SectionHeader title="Continue learning" />
          <ListRow
            testID="practice-resume"
            icon="play"
            title={sourceMeta(cont.session.source, cont.session.ref ?? undefined).title}
            subtitle={continueSubtitle(cont.session)}
            onPress={() => go(continueHref(cont.session))}
          />
        </View>
      ) : cont?.kind === 'device' ? (
        <View style={styles.section}>
          <SectionHeader title="Continue learning" />
          <ListRow
            testID="practice-resume"
            icon="play"
            title={sourceMeta(cont.resume.source, cont.resume.ref).title}
            subtitle={`${cont.resume.answered} of ${cont.resume.total} answered${cont.resume.session ? ' · continue from the next question' : ''} · saved on this device`}
            onPress={() => go(resumeHref(cont.resume))}
          />
        </View>
      ) : null}

      {/* C. Recommended from this learner's own evidence */}
      {recsQ.data?.recommendations.length ? (
        <View style={styles.section} testID="practice-recommendations">
          <SectionHeader title="Recommended for you" subtitle="Based on your answers and reviews" />
          <View style={styles.list}>
            {recsQ.data.recommendations.slice(0, 3).map((r) => (
              <ListRow key={r.kind + r.word_ids.join(',')} testID={`rec-${r.kind}`}
                icon={RECOMMENDATION_ICON[r.kind] as React.ComponentProps<typeof Icon>['name']} tone={recommendationTone(r.kind)}
                title={r.title} subtitle={r.reason} onPress={r.href ? () => go(r.href!) : undefined} />
            ))}
          </View>
        </View>
      ) : null}

      {/* D + E. Learning modes (reviews first when due) */}
      <View style={styles.section}>
        <SectionHeader title="Ways to practise" />
        <View style={styles.list}>
          <ModeCard
            testID="mode-review"
            icon={ov && ov.reviews.overdue > 0 ? 'clock-alert-outline' : 'clock-outline'}
            tone={ov && ov.reviews.overdue > 0 ? 'warning' : 'brand'}
            title="Smart Review"
            text="Words you are most likely to forget come first. Mastered words come back now and then."
            meta={ov ? reviewMeta(ov.reviews) : undefined}
            disabled={!!ov && ov.reviews.due === 0}
            onPress={() => go('/session?source=smart')}
          />
          <ModeCard
            testID="mode-new"
            icon="star-four-points-outline"
            title="Learn new words"
            text="Meet each word with an example, then check that it makes sense."
            meta={ov ? (ov.new_available ? `${ov.new_available} ready today` : "You've reached today's new words") : undefined}
            disabled={!!ov && ov.new_available === 0}
            onPress={() => go('/session?source=new')}
          />
          <ModeCard
            testID="mode-strengthen"
            icon="dumbbell"
            title="Practise and strengthen"
            text="Work on the words you find hardest."
            meta={ov ? (ov.weak_count ? `${ov.weak_count} ${ov.weak_count === 1 ? 'word needs' : 'words need'} work` : 'No weak words yet') : undefined}
            disabled={!!ov && ov.weak_count === 0}
            onPress={() => go('/session?source=weak')}
          />
          <ModeCard
            testID="mode-paths"
            icon="map-marker-path"
            title="Learning paths"
            text="A step-by-step plan for one goal, built from the words you already know."
            onPress={() => go('/paths')}
          />
          <ModeCard
            testID="mode-expressions"
            icon="format-quote-open"
            title="Phrasal verbs & expressions"
            text="“Put off”, “keep in mind”, “break the ice”: what they mean and how to use them."
            onPress={() => go('/expressions')}
          />
          <ModeCard
            testID="mode-speaking"
            icon="microphone-outline"
            title="Speaking practice"
            text="Listen, then say a word or sentence. Pronunciation feedback when it's available."
            onPress={() => go('/speaking')}
          />
          <ModeCard
            testID="mode-scenarios"
            icon="forum-outline"
            title="Real-world English"
            text="Short situations at work, while travelling or with friends: choose what to say and why."
            onPress={() => go('/scenarios')}
          />
        </View>
      </View>

      {/* F. Focused practice */}
      <View style={styles.section}>
        <SectionHeader title="Focused practice" subtitle="Choose exactly what to work on" />
        <View style={styles.list}>
          <ListRow testID="focus-saved" icon="bookmark-outline" title="Saved words"
            subtitle={ov ? (ov.saved_count ? `${ov.saved_count} saved` : 'Save words to practise them here') : undefined}
            onPress={ov && ov.saved_count ? () => go('/session?source=saved') : () => router.push('/(tabs)/saved' as Href)} />
          <ListRow testID="focus-listening" icon="headphones" tone="neutral" title="Listening practice"
            subtitle={ov && ov.practised_count ? 'Hear words you have met, then choose or spell them' : 'Practise some words first'}
            onPress={() => go('/session?source=listening')} />
          <ListRow testID="focus-slipping" icon="trending-down" tone="neutral" title="Words slipping away"
            subtitle="Words you are starting to forget" onPress={() => go('/review')} />
          <ListRow testID="focus-confused" icon="call-split" tone="neutral" title="Easily confused words"
            subtitle="Borrow or lend? Say or tell? See the difference" onPress={() => go('/comparisons')} />
          <ListRow testID="focus-related" icon="graph-outline" tone="neutral" title="Related words"
            subtitle="Open any word and choose “Explore connected words”" onPress={() => router.push('/(tabs)/discover' as Href)} />
        </View>

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>By level</AppText>
        <View style={styles.wrap}>
          {LEVELS.map((l) => (
            <Chip key={l} label={l} onPress={() => go(`/session?source=level&ref=${l}`)} accessibilityLabel={`Practise ${l} words`} testID={`practice-level-${l}`} />
          ))}
        </View>

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>By topic</AppText>
        {topicsQ.isLoading ? (
          <Skeleton height={64} rounded={20} />
        ) : topicsQ.isError ? (
          <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
        ) : (
          <View style={styles.list}>
            {(showTopics ? topics : topics.slice(0, 3)).map((t) => (
              <ListRow key={t.slug} testID={`topic-practice-${t.slug}`} icon={t.icon as React.ComponentProps<typeof Icon>['name']}
                title={t.name} subtitle={`${t.word_count} words`} onPress={() => go(`/session?source=topic&ref=${t.slug}`)} />
            ))}
            {topics.length > 3 ? (
              <Pressable onPress={() => setShowTopics((v) => !v)} accessibilityRole="button" style={styles.more} testID="topics-toggle">
                <AppText variant="label" color={colors.brand}>{showTopics ? 'Show fewer topics' : `Show all ${topics.length} topics`}</AppText>
              </Pressable>
            ) : null}
          </View>
        )}
      </View>

      {/* More ways to learn (existing features, collapsed) */}
      <View style={styles.section}>
        <Pressable onPress={() => setShowMore((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: showMore }} style={styles.disclosure} testID="more-ways-toggle">
          <AppText variant="heading">More ways to learn</AppText>
          <Icon name={showMore ? 'chevron-up' : 'chevron-down'} size={22} color={colors.muted} />
        </Pressable>
        {showMore ? (
          <View style={[styles.list, { marginTop: 12 }]}>
            <ListRow testID="read-learn-card" icon="book-open-page-variant" title="Read and learn" subtitle="Tap words in short articles" onPress={() => go('/read')} />
            <ListRow testID="learn-anything-card" icon="file-import-outline" tone="neutral" title="Learn from your text" subtitle="Paste text or upload a PDF" onPress={() => go('/import')} />
            <ListRow testID="visual-capture-card" icon="camera-outline" tone="neutral" title="Capture words" subtitle="Scan a textbook page or your notes" onPress={() => go('/visual-capture')} />
            <ListRow testID="exams-card" icon="school-outline" tone="neutral" title="Exam preparation" subtitle="Word lists for your target exam" onPress={() => go('/exams')} />
          </View>
        ) : null}
      </View>
    </Screen>
  );
}

function DailyStat({ value, label, warn }: { value: number; label: string; warn?: boolean }) {
  const { colors } = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <AppText variant="heading" color={warn ? colors.onWarningSoft : colors.onSurface}>{value}</AppText>
      <AppText variant="caption" color={colors.muted}>{label}</AppText>
    </View>
  );
}

function ModeCard({ icon, tone = 'brand', title, text, meta, onPress, disabled, testID }: {
  icon: React.ComponentProps<typeof Icon>['name']; tone?: 'brand' | 'warning'; title: string; text: string;
  meta?: string; onPress: () => void; disabled?: boolean; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const fg = tone === 'warning' ? colors.warning : colors.brand;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled }}
      accessibilityLabel={`${title}. ${meta ?? ''}`}
      style={({ pressed }) => [styles.mode, disabled && { opacity: 0.6 }, pressed && { backgroundColor: colors.surfaceTertiary }]}
    >
      <View style={[styles.modeIcon, { backgroundColor: tone === 'warning' ? colors.warningSoft : colors.brandTertiary }]}>
        <Icon name={icon} size={22} color={fg} />
      </View>
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{title}</AppText>
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{text}</AppText>
        {meta ? <AppText variant="caption" weight="medium" color={tone === 'warning' ? colors.onWarningSoft : colors.onSurfaceTertiary} style={{ marginTop: 6 }}>{meta}</AppText> : null}
      </View>
      {!disabled ? <Icon name="chevron-right" size={22} color={colors.muted} /> : null}
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  section: { marginTop: t.layout.sectionGap },
  list: { gap: t.spacing.md },
  daily: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg, ...t.shadow.sm },
  dailyStats: { flexDirection: 'row', marginTop: t.spacing.lg, gap: t.spacing.md },
  mode: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, padding: t.spacing.lg,
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg, borderWidth: 1, borderColor: t.colors.border,
  },
  modeIcon: { width: 44, height: 44, borderRadius: t.radius.md, alignItems: 'center', justifyContent: 'center' },
  sub: { marginTop: 20, marginBottom: 10 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  more: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center' },
  disclosure: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: t.layout.minTouch },
}));
