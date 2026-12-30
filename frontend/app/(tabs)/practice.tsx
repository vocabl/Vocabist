import React, { useCallback, useState } from 'react';
import { clientClock, clockQuery } from '@/src/utils/dailyPlan';
import { goalA11yLabel, goalLabel, goalProgress, homeSummaryKey, type GoalSummary } from '@/src/utils/dailyGoal';
import { useLocalDay } from '@/src/hooks/useLocalDay';
import { DayMetrics } from '@/src/components/learning/DayMetrics';
import { View, Pressable } from 'react-native';
import { useFocusEffect, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, stageTones, useTheme } from '@/src/theme';
import { TactilePress } from '@/src/components/Motion';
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
import { useCapabilities } from '@/src/api/capabilities';
import { CEFR_LEVELS, LEVEL_NAMES } from '@/src/utils/cefr';

type Topic = { slug: string; name: string; icon: string; word_count: number };
type Overview = {
  new_available: number;
  // learning_due / maintenance_* / estimates come from Smart Review; older APIs omit them
  reviews: ReviewCounts;
  weak_count: number; saved_count: number; practised_count: number;
};
type Summary = GoalSummary;

export default function Practice() {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stage = stageTones[scheme];
  const router = useRouter();
  const { user } = useAuth();
  const go = (href: string) => router.push(href as Href);
  // Without pronunciation assessment the speaking screen is listen-and-repeat: say so.
  const speakingScored = !useCapabilities().unavailable('speaking_assessment');

  const overviewQ = useQuery({ queryKey: ['practice-overview'], queryFn: () => api<Overview>(`/practice/overview?${clockQuery()}`) });
  const day = useLocalDay();
  const summaryQ = useQuery({ queryKey: homeSummaryKey(clientClock(), day), queryFn: () => api<Summary>(`/home/summary?${clockQuery()}`) });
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
      <ScreenHeader title="Practice" subtitle="Choose your training mode" />

      {/* Colour-blocked quick-launch studio: Smart Session + Word Arcade */}
      <View style={styles.launchGrid}>
        <TactilePress
          haptic
          onPress={() => go(ov && ov.reviews.due > 0 ? '/session?source=smart' : '/session?source=new')}
          accessibilityRole="button"
          accessibilityLabel="Quick session"
          containerStyle={styles.launchCell}
          style={[styles.launchTile, { backgroundColor: stage.heroBg }]}
        >
          <AppText variant="overline" color={stage.heroMuted} style={styles.launchOverline}>
            {ov && ov.reviews.due > 0 ? 'Smart Review' : 'Daily Mix'}
          </AppText>
          <AppText variant="heading" color={stage.heroInk} style={{ marginTop: 4 }}>
            {ov && ov.reviews.due > 0 ? `${ov.reviews.due} due` : 'New words'}
          </AppText>
          <AppText variant="caption" color={stage.heroMuted} style={{ marginTop: 2 }} numberOfLines={2}>
            {ov ? `${ov.new_available} ready · tap to start` : 'Quick recall session'}
          </AppText>
        </TactilePress>

        <TactilePress
          haptic
          testID="practice-open-games"
          onPress={() => go('/games')}
          accessibilityRole="button"
          accessibilityLabel="Games, 6 playable games"
          containerStyle={styles.launchCell}
          style={[styles.launchTile, { backgroundColor: stage.arcadeBg }]}
        >
          <AppText variant="overline" color={stage.arcadeInk} style={styles.launchOverline}>
            Word Arcade
          </AppText>
          <AppText variant="heading" color={stage.arcadeInk} style={{ marginTop: 4 }}>
            Games
          </AppText>
          <AppText variant="caption" color={stage.arcadeInk} style={{ marginTop: 2, opacity: 0.9 }} numberOfLines={2}>
            6 playable games · Match, Blitz &amp; more
          </AppText>
        </TactilePress>
      </View>

      {/* Ask Raman stage strip */}
      <TactilePress
        haptic
        testID="practice-open-raman"
        onPress={() => go('/raman')}
        accessibilityRole="button"
        accessibilityLabel="Ask Raman, Grounded tutor"
        style={styles.ramanStrip}
      >
        <View style={[styles.ramanBadge, { backgroundColor: colors.brandTertiary }]}>
          <Icon name="book-education-outline" size={20} color={colors.brand} />
        </View>
        <View style={{ flex: 1 }}>
          <AppText variant="bodyStrong">Ask Raman</AppText>
          <AppText variant="caption" color={colors.muted} numberOfLines={1}>
            Grounded tutor · Word differences, sentences &amp; exam prep
          </AppText>
        </View>
        <Icon name="arrow-right" size={18} color={colors.brand} />
      </TactilePress>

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
                {goalProgress(sm).complete ? "Today's goal is done" : goalLabel(goalProgress(sm))}
              </AppText>
              <ProgressBar value={goalProgress(sm).fraction} style={{ marginTop: 10 }}
                accessibilityLabel={goalA11yLabel(goalProgress(sm))} />
              <View style={{ marginTop: 12 }}><DayMetrics today={sm.today} testID="practice-day-metrics" /></View>
            </>
          ) : null}
          <View style={styles.dailyStats}>
            <DailyStat value={ov.new_available} label="new words ready" />
            <DailyStat value={ov.reviews.due} label={ov.reviews.due === 1 ? 'review due' : 'reviews due'} warn={ov.reviews.overdue > 0} />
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

      {/* 1. Daily learning */}
      <View style={styles.section} testID="practice-group-daily">
        <SectionHeader title="Daily learning" />
        <View style={styles.list}>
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
            testID="mode-strengthen"
            icon="dumbbell"
            title="Strengthen weak words"
            text="Work on the words you find hardest."
            meta={ov ? (ov.weak_count ? `${ov.weak_count} ${ov.weak_count === 1 ? 'word needs' : 'words need'} work` : 'No weak words yet') : undefined}
            disabled={!!ov && ov.weak_count === 0}
            onPress={() => go('/session?source=weak')}
          />
        </View>
      </View>

      {/* 2. Skills */}
      <View style={styles.section} testID="practice-group-skills">
        <SectionHeader title="Skills" />
        <View style={styles.list}>
          <ListRow testID="mode-speaking" icon="microphone-outline"
            title={speakingScored ? 'Speaking practice' : 'Listen & Repeat'}
            subtitle={speakingScored
              ? 'Say words aloud and get pronunciation feedback'
              : 'Hear a word, say it aloud. No scoring yet.'}
            onPress={() => go('/speaking')} />
          <ListRow testID="focus-listening" icon="headphones" title="Listening"
            subtitle={ov && ov.practised_count ? 'Hear a word, then choose or spell it' : 'Practise some words first'}
            onPress={() => go('/session?source=listening')} />
          <ListRow testID="mode-listening" icon="headphones-box" title="Listening exercises"
            subtitle="Conversations and short talks with questions" onPress={() => go('/listening')} />
          <ListRow testID="mode-drills" icon="account-voice" title="Listen and Repeat drills"
            subtitle="Sounds, stress, linking and everyday sentences" onPress={() => go('/drills')} />
          <ListRow testID="mode-scenarios" icon="forum-outline" title="Real-world English"
            subtitle="What to say at work, travelling or with friends"
            onPress={() => go('/scenarios')} />
          <ListRow testID="focus-confused" icon="call-split" tone="neutral" title="Easily confused words"
            subtitle="Borrow or lend? Say or tell? See the difference" onPress={() => go('/comparisons')} />
        </View>
      </View>

      {/* 3. Structured learning */}
      <View style={styles.section} testID="practice-group-structured">
        <SectionHeader title="Structured learning" />
        <View style={styles.list}>
          <ListRow testID="mode-paths" icon="map-marker-path" title="Learning paths"
            subtitle="A step-by-step plan for one goal, built from the words you already know." onPress={() => go('/paths')} />
          <ListRow testID="exams-card" icon="school-outline" title="Exam preparation"
            subtitle="Word lists for your target exam" onPress={() => go('/exams')} />
          <ListRow testID="mode-expressions" icon="format-quote-open" title="Phrasal verbs & expressions"
            subtitle="“Put off”, “keep in mind”, “break the ice”: what they mean and how to use them." onPress={() => go('/expressions')} />
        </View>

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Practise a level</AppText>
        <View style={styles.wrap}>
          {CEFR_LEVELS.map((l) => (
            <Chip key={l} label={l} onPress={() => go(`/session?source=level&ref=${l}`)} accessibilityLabel={`Practise ${l} words, ${LEVEL_NAMES[l]}`} testID={`practice-level-${l}`} />
          ))}
        </View>

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Practise a topic</AppText>
        {topicsQ.isLoading ? (
          <Skeleton height={64} rounded={20} />
        ) : topicsQ.isError ? (
          <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
        ) : (
          <View style={styles.list}>
            {(showTopics ? topics : topics.slice(0, 3)).map((t) => (
              <ListRow key={t.slug} testID={`topic-practice-${t.slug}`} icon={t.icon as React.ComponentProps<typeof Icon>['name']} tone="neutral"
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

      {/* 4. Learning tools: always visible (Phase 7) */}
      <View style={styles.section} testID="practice-group-tools">
        <SectionHeader title="Learning tools" subtitle="Your saved words, texts, photos and articles" />
        <View style={styles.list}>
          <ListRow testID="focus-saved" icon="bookmark-outline" tone="neutral" title="Saved words"
            subtitle={ov ? (ov.saved_count ? `${ov.saved_count} saved · practise them` : 'Save words to practise them here') : undefined}
            onPress={ov && ov.saved_count ? () => go('/session?source=saved') : () => router.push('/(tabs)/saved' as Href)} />
          <ListRow testID="learn-anything-card" icon="file-import-outline" tone="neutral" title="Learn from your text" subtitle="Paste text or upload a PDF" onPress={() => go('/import')} />
          <ListRow testID="visual-capture-card" icon="camera-outline" tone="neutral" title="Capture words" subtitle="Scan a textbook page or your notes" onPress={() => go('/visual-capture')} />
          <ListRow testID="read-learn-card" icon="book-open-page-variant" tone="neutral" title="Read and learn" subtitle="Tap words in short articles" onPress={() => go('/read')} />
        </View>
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
  launchGrid: {
    flexDirection: 'row',
    gap: t.spacing.sm,
  },
  launchCell: {
    flex: 1,
    minWidth: 0,
  },
  launchTile: {
    flex: 1,
    minHeight: 112,
    borderRadius: t.radius.lg,
    padding: t.spacing.lg,
    justifyContent: 'center',
  },
  launchOverline: {
    textTransform: 'uppercase',
    letterSpacing: 0.7,
    fontSize: 10.5,
  },
  ramanStrip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    marginTop: t.spacing.sm,
    marginBottom: t.spacing.md,
    padding: t.spacing.md,
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary,
  },
  ramanBadge: {
    width: 40,
    height: 40,
    borderRadius: t.radius.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  section: { marginTop: t.layout.sectionGap },
  list: { gap: t.spacing.xs },
  daily: {
    backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.lg,
    padding: t.spacing.lg,
  },
  dailyStats: { flexDirection: 'row', marginTop: t.spacing.lg, gap: t.spacing.md },
  mode: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md,
    paddingVertical: t.spacing.md, paddingHorizontal: 2,
    borderBottomWidth: 1, borderBottomColor: t.colors.divider,
  },
  modeIcon: { width: 44, height: 44, borderRadius: t.radius.md, alignItems: 'center', justifyContent: 'center' },
  sub: { marginTop: 20, marginBottom: 10 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  more: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center' },
}));
