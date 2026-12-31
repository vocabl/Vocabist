import React, { useState } from 'react';
import { isCefrLevel, LEVEL_NAMES } from '@/src/utils/cefr';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { WeeklyActivity, type ActivityDay } from '@/src/components/learning/WeeklyActivity';
import { CoverageRow, MeasureRow, RateRow } from '@/src/components/progress/ProgressParts';
import { api, ApiError } from '@/src/api/client';
import { tabHref } from '@/src/navigation';
import { clientClock, clockQuery } from '@/src/utils/dailyPlan';
import {
  memoryInsightLines, readingLine, skillRows, type MemoryInsights, type Reading, type Skills,
} from '@/src/utils/learning';

type Rate = { correct: number; answered?: number; wrong?: number; accuracy: number | null };
type Overview = {
  is_new_student: boolean;
  counts: { encountered: number; learned: number; mastered: number; in_review: number; due: number; overdue: number };
  activity: null | {
    days: ActivityDay[];
    last_7: { answered: number; correct: number; new_words: number; active_days: number };
    last_30: { answered: number; correct: number; new_words: number; active_days: number };
  };
  recall: null | {
    all_time: Rate; recent_7: Rate; first_try: Rate; review: Rate; min_answers: number;
    weekly: { start: string; end: string; answered: number; accuracy: number | null }[];
  };
  levels: { cefr: string; available: number; encountered: number; learned: number; mastered: number }[];
  topics: null | { slug: string; name: string; available: number; encountered: number; learned: number; mastered: number; due: number }[];
  strengthen: { word_id: string; headword: string; cefr?: string; simple_definition?: string; reasons: string[] }[];
  sessions: null | { label: string; date: string; answered: number; correct: number; accuracy: number | null; minutes: number | null; words: number | null }[];
  next_step: { kind: string; title: string; action: string; href: string };
  streak: { current: number; longest: number };
  student_level?: string | null;
  /** Smart Review model estimates (API with migration 017); older APIs omit it. */
  memory?: {
    is_estimate: true; note: string; estimated_recall: number | null; words_estimated: number;
    stages: Record<'exposure' | 'recognition' | 'independent_recall' | 'contextual_use' | 'long_term_retention', number>;
    mastered_now: number; mastered_ever: number; upcoming: number[];
  };
  /** Newer APIs: Smart Review insights, accuracy per skill and reading activity. */
  memory_insights?: MemoryInsights;
  skills?: Skills | null;
  reading?: Reading | null;
  /** M1.0 milestones, XP & authoritative FSRS mastery stages from /progress/overview. */
  mastery_stages?: Record<'SEEN' | 'LEARNING' | 'RECALLING' | 'MASTERED', number>;
  xp?: number;
  achievements?: { key: string; title: string; desc: string; goal: number; value: number; unlocked: boolean; progress: number }[];
  /** M1.1 Adaptive Vocabulary Intelligence summary (FSRS-authoritative). */
  adaptive_summary?: null | {
    fsrs_authoritative: boolean;
    confusion_pairs: { word_a_id: string; word_b_id: string; word_a: string; word_b: string; frequency: number; improving: boolean | null; href: string; reason: string }[];
    weakest_skills: { skill: string; answered: number; accuracy: number | null; evidence_level: string; status: string }[];
    weak_words_count: number;
    weak_words?: { word_id: string; headword: string; recent_misses: number; is_overdue: boolean; reasons: string[] }[];
    recommendations: { kind: string; title: string; reason: string; href: string | null; priority_reason?: string }[];
    insufficient_data: boolean;
    response_time: { slow_correct_hesitations: number; slow_incorrect: number; timing_missing: number };
  };
};

const STAGE_LABELS: [keyof NonNullable<Overview['memory']>['stages'], string][] = [
  ['exposure', 'Seen'], ['recognition', 'Recognised'], ['independent_recall', 'Recalled from memory'],
  ['contextual_use', 'Used in context'], ['long_term_retention', 'Long-term'],
];

const levelName = (c: string) => (isCefrLevel(c) ? LEVEL_NAMES[c] : c);

function niceDate(iso: string, locale?: string) {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  const today = new Date();
  const diff = Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime() - dt.getTime()) / 86400000);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Yesterday';
  try { return dt.toLocaleDateString(locale, { weekday: 'short', day: 'numeric', month: 'short' }); } catch { return iso; }
}

export default function ProgressScreen() {
  const styles = useStyles();
  const { locale } = usePreferences();
  const { colors } = useTheme();
  const router = useRouter();
  const go = (href: string) => router.push(href as Href);
  // Same clock as Home and the daily plan (device zone + offset), so the server resolves
  // the same learning day and new-word allowance.
  const clock = clientClock();
  const q = useQuery({
    queryKey: ['progress-overview', clock.tz ?? '', clock.tz_offset],
    queryFn: () => api<Overview>(`/progress/overview?${clockQuery(clock)}`),
  });
  const [allTopics, setAllTopics] = useState(false);
  const o = q.data;

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace(tabHref('profile')))}
      hitSlop={8} accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="progress-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  const header = (
    <View style={{ marginBottom: 20 }}>
      {back}
      <AppText variant="display" accessibilityRole="header">Your progress</AppText>
      <AppText variant="body" color={colors.muted} style={{ marginTop: 2 }}>See how your vocabulary is growing.</AppText>
    </View>
  );

  if (q.isLoading) {
    return (
      <Screen testID="progress-screen">
        {header}
        <Skeleton height={120} rounded={20} />
        <Skeleton height={220} rounded={20} style={{ marginTop: 20 }} />
        <Skeleton height={160} rounded={20} style={{ marginTop: 20 }} />
      </Screen>
    );
  }
  if (!o) {
    const err = q.error;
    const offline = err instanceof ApiError && err.network;
    const expired = err instanceof ApiError && err.status === 401;
    return (
      <Screen testID="progress-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
        {header}
        <EmptyState
          testID="progress-error"
          icon={offline ? 'wifi-off' : 'alert-circle-outline'}
          title={offline ? "You're offline" : expired ? 'Please sign in again' : "Couldn't load your progress"}
          description={offline ? 'Your progress is safe. Connect to see it.' : 'Please try again in a moment.'}
          action={{ label: 'Try again', onPress: () => q.refetch(), testID: 'progress-retry' }}
        />
      </Screen>
    );
  }

  const c = o.counts;
  if (o.is_new_student) {
    return (
      <Screen testID="progress-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
        {header}
        <EmptyState
          testID="progress-new"
          icon="sprout-outline"
          title="Your learning journey starts here"
          description="Complete your first practice session. The words you learn, your reviews and your accuracy will appear here as you go."
          action={{ label: 'Start learning', onPress: () => go('/session?source=new'), testID: 'progress-start' }}
          secondaryAction={{ label: 'Explore vocabulary', onPress: () => router.push(tabHref('discover')) }}
        />
      </Screen>
    );
  }

  const topics = o.topics ?? [];
  const shownTopics = allTopics ? topics : topics.slice(0, 4);

  return (
    <Screen testID="progress-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {header}

      {/* I. Next step */}
      <View style={styles.next} testID="progress-next">
        <AppText variant="overline" color={colors.brand}>Next step</AppText>
        <AppText variant="heading" style={{ marginTop: 4 }}>{o.next_step.title}</AppText>
        <Button label={o.next_step.action} onPress={() => go(o.next_step.href)} size="md" style={{ marginTop: 12, alignSelf: 'flex-start' }} testID="progress-next-action" />
      </View>

      {/* B. Vocabulary */}
      <View style={styles.section}>
        <SectionHeader title="Your vocabulary" subtitle="These overlap: every mastered word is also a learned word." />
        <View testID="progress-counts">
          <MeasureRow value={c.encountered} label="Words practised" help="Words you have answered at least one question about." testID="count-encountered" />
          <MeasureRow value={c.learned} label="Words learned" help="Practised words you are learning, recalling or have mastered." testID="count-learned" />
          <MeasureRow value={c.mastered} label="Words mastered" help="Recalled correctly and reliably several times in a row." testID="count-mastered" />
          <MeasureRow value={c.in_review} label="In your reviews" help={c.due ? `${c.due} due now${c.overdue ? `, ${c.overdue} overdue` : ''}. Mastered words leave this list.` : 'None due right now. Mastered words leave this list.'} testID="count-in-review" />
        </View>
        {o.streak.current > 1 || o.streak.longest > 1 ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
            {o.streak.current > 1 ? `${o.streak.current}-day practice streak. ` : ''}Longest streak: {o.streak.longest} days.
          </AppText>
        ) : null}
      </View>

      {/* C. Activity */}
      <View style={styles.section}>
        <SectionHeader title="Learning activity" subtitle="Counted from answered questions only" />
        {!o.activity ? (
          <InlineNotice message="Activity is unavailable right now." action={{ label: 'Retry', onPress: () => q.refetch() }} />
        ) : (
          <>
            <WeeklyActivity
              testID="progress-week"
              days={o.activity.days.slice(-7)}
              caption={`Last 7 days · active on ${o.activity.last_7.active_days} ${o.activity.last_7.active_days === 1 ? 'day' : 'days'}`}
              stats={[
                { value: String(o.activity.last_7.answered), label: 'Answers' },
                { value: String(o.activity.last_7.new_words), label: 'New words' },
                { value: o.activity.last_7.answered ? `${Math.round((100 * o.activity.last_7.correct) / o.activity.last_7.answered)}%` : '–', label: 'Correct' },
              ]}
            />
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }} testID="progress-30">
              Last 30 days: {o.activity.last_30.answered} answers, {o.activity.last_30.new_words} new words, active on {o.activity.last_30.active_days} days.
            </AppText>
          </>
        )}
      </View>

      {/* D. Recall */}
      <View style={styles.section}>
        <SectionHeader title="Recall" subtitle="How often your answers were right. This is not the same as long-term memory." />
        {!o.recall ? (
          <InlineNotice message="Recall figures are unavailable right now." action={{ label: 'Retry', onPress: () => q.refetch() }} />
        ) : (
          <View testID="progress-recall">
            <RateRow label="All answers" help="Every answer you have given" accuracy={o.recall.all_time.accuracy}
              correct={o.recall.all_time.correct} total={o.recall.all_time.correct + (o.recall.all_time.wrong ?? 0)} minAnswers={o.recall.min_answers} />
            <RateRow label="Last 7 days" help="Your recent answers" accuracy={o.recall.recent_7.accuracy}
              correct={o.recall.recent_7.correct} total={o.recall.recent_7.answered ?? 0} minAnswers={o.recall.min_answers} />
            <RateRow label="First try" help="Your first answer to a new word (last 30 days)" accuracy={o.recall.first_try.accuracy}
              correct={o.recall.first_try.correct} total={o.recall.first_try.answered ?? 0} minAnswers={o.recall.min_answers} />
            <RateRow label="Reviews" help="Answers to words you had seen before (last 30 days)" accuracy={o.recall.review.accuracy}
              correct={o.recall.review.correct} total={o.recall.review.answered ?? 0} minAnswers={o.recall.min_answers} />
            {o.recall.weekly.filter((w) => w.accuracy != null).length >= 2 ? (
              <View style={styles.trend} testID="progress-trend" accessible
                accessibilityLabel={`Weekly accuracy: ${o.recall.weekly.map((w) => (w.accuracy == null ? 'not enough answers' : `${w.accuracy} percent`)).join(', ')}`}>
                <AppText variant="caption" color={colors.muted}>Accuracy by week, oldest first</AppText>
                <View style={styles.trendRow}>
                  {o.recall.weekly.map((w, i) => (
                    <View key={i} style={{ flex: 1, alignItems: 'center' }}>
                      <AppText variant="label">{w.accuracy == null ? '–' : `${w.accuracy}%`}</AppText>
                      <AppText variant="caption" color={colors.muted}>{i === 3 ? 'This week' : `${3 - i} wk ago`}</AppText>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}
          </View>
        )}
      </View>

      {/* D2. Skills and reading */}
      {skillRows(o.skills).some((r) => r.answered > 0) || readingLine(o.reading) ? (
        <View style={styles.section} testID="progress-skills">
          <SectionHeader title="Skills" subtitle="Accuracy by kind of question, last 30 days" />
          {skillRows(o.skills).map((r) => (
            <RateRow key={r.key} label={r.label} help={r.help} accuracy={r.accuracy} correct={r.correct}
              total={r.answered} minAnswers={o.recall?.min_answers ?? 5} />
          ))}
          {readingLine(o.reading) ? (
            <AppText variant="body" style={{ marginTop: 10 }} testID="progress-reading">{readingLine(o.reading)}</AppText>
          ) : null}
        </View>
      ) : null}

      {/* E. Memory: model estimates, labelled as such */}
      {o.memory && o.memory.words_estimated > 0 ? (
        <View style={styles.section} testID="progress-memory">
          <SectionHeader title="Memory (estimate)" subtitle={o.memory.note} />
          {o.memory.estimated_recall != null ? (
            <AppText variant="heading" testID="progress-memory-recall">
              {`About ${Math.round(o.memory.estimated_recall * 100)}% chance of recalling a practised word today`}
            </AppText>
          ) : null}
          <View style={{ gap: 6, marginTop: 10 }}>
            {STAGE_LABELS.map(([k, label]) => (
              <View key={k} style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
                <AppText variant="body">{label}</AppText>
                <AppText variant="label">{o.memory!.stages[k]}</AppText>
              </View>
            ))}
          </View>
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }} testID="progress-memory-mastered">
            {`${o.memory.mastered_now} mastered now${o.memory.mastered_ever > o.memory.mastered_now ? ` · ${o.memory.mastered_ever} mastered at some point` : ''} · ${o.memory.upcoming.reduce((a, b) => a + b, 0)} reviews in the next 7 days`}
          </AppText>
          {o.memory.upcoming.length > 0 ? (
            <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 6, height: 48, marginTop: 10 }} testID="progress-memory-forecast">
              {o.memory.upcoming.slice(0, 7).map((count, i) => {
                const max = Math.max(1, ...o.memory!.upcoming.slice(0, 7));
                const h = count > 0 ? Math.max(8, Math.round((count / max) * 32)) : 4;
                return (
                  <View key={i} style={{ flex: 1, alignItems: 'center', gap: 2 }}>
                    <View style={{ width: '100%', height: h, borderRadius: 4, backgroundColor: count > 0 ? colors.brand : colors.surfaceTertiary }} />
                    <AppText variant="caption" color={colors.muted}>{count}</AppText>
                  </View>
                );
              })}
            </View>
          ) : null}
          {memoryInsightLines(o.memory_insights).length ? (
            <View style={{ gap: 8, marginTop: 12 }} testID="progress-memory-insights">
              {memoryInsightLines(o.memory_insights).map((l) => (
                <View key={l.key} testID={`progress-insight-${l.key}`}>
                  <AppText variant="body">{l.text}</AppText>
                  {l.words.length ? (
                    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 4 }}>
                      {l.words.map((w) => (
                        <Pressable key={w.word_id} onPress={() => go(`/word/${w.word_id}`)} accessibilityRole="link"
                          accessibilityLabel={`Open ${w.headword}`} hitSlop={6} style={{ minHeight: 32, justifyContent: 'center' }}>
                          <AppText variant="label" color={colors.brand}>{w.headword}</AppText>
                        </Pressable>
                      ))}
                    </View>
                  ) : null}
                </View>
              ))}
            </View>
          ) : null}
        </View>
      ) : null}

      {/* E2. Authoritative FSRS Mastery Stages (M1.0) */}
      {o.mastery_stages ? (
        <View style={styles.section} testID="progress-mastery-stages">
          <SectionHeader title="Mastery stages" subtitle="Derived directly from FSRS-6 review history" />
          <View style={{ flexDirection: 'row', gap: 8 }}>
            {(['SEEN', 'LEARNING', 'RECALLING', 'MASTERED'] as const).map((st) => (
              <View key={st} style={{ flex: 1, padding: 10, borderRadius: 12, backgroundColor: colors.surfaceSecondary, alignItems: 'center', gap: 2 }}>
                <AppText variant="heading">{o.mastery_stages![st]}</AppText>
                <AppText variant="caption" color={colors.muted}>{st}</AppText>
              </View>
            ))}
          </View>
        </View>
      ) : null}

      {/* E2b. Adaptive Vocabulary Intelligence (M1.1) */}
      {o.adaptive_summary ? (
        <View style={styles.section} testID="progress-adaptive">
          <SectionHeader
            title="Adaptive learning"
            subtitle="Deterministic priorities based on your practice history · FSRS-6 schedules reviews"
          />
          {o.adaptive_summary.insufficient_data ? (
            <View style={{ gap: 10 }}>
              <AppText variant="body" color={colors.muted} testID="progress-adaptive-empty">
                Complete a few more practice answers to unlock personalised skill and confusion insights.
              </AppText>
              {o.adaptive_summary.recommendations.length > 0 ? (
                <View style={{ gap: 6 }} testID="progress-adaptive-recs">
                  <AppText variant="label">Suggested next step</AppText>
                  {o.adaptive_summary.recommendations.slice(0, 2).map((rec) => (
                    <Pressable
                      key={rec.kind}
                      onPress={() => rec.href && go(rec.href)}
                      accessibilityRole="button"
                      accessibilityLabel={rec.title}
                      style={({ pressed }) => [styles.wordRow, { borderRadius: 12, backgroundColor: colors.surfaceSecondary }, pressed && { opacity: 0.8 }]}
                      testID={`adaptive-rec-${rec.kind}`}
                    >
                      <View style={{ flex: 1 }}>
                        <AppText variant="bodyStrong">{rec.title}</AppText>
                        <AppText variant="caption" color={colors.muted}>{rec.reason}</AppText>
                      </View>
                      <Icon name="chevron-right" size={18} color={colors.brand} />
                    </Pressable>
                  ))}
                </View>
              ) : null}
            </View>
          ) : (
            <View style={{ gap: 12 }}>
              {o.adaptive_summary.weakest_skills.length > 0 ? (
                <View style={{ gap: 4 }} testID="progress-adaptive-skills">
                  <AppText variant="label">Skills to strengthen</AppText>
                  {o.adaptive_summary.weakest_skills.map((sk) => (
                    <AppText key={sk.skill} variant="caption" color={colors.muted}>
                      {`${sk.skill.replace(/_/g, ' ')}: ${sk.accuracy ?? 0}% across ${sk.answered} attempts (${sk.evidence_level} evidence)`}
                    </AppText>
                  ))}
                </View>
              ) : o.adaptive_summary.response_time.slow_correct_hesitations > 0 ? (
                <AppText variant="caption" color={colors.muted} testID="progress-adaptive-fluency">
                  {`Accuracy looks strong. ${o.adaptive_summary.response_time.slow_correct_hesitations} slower correct recalls noted — hesitation is not a knowledge failure.`}
                </AppText>
              ) : null}
              {o.adaptive_summary.weak_words && o.adaptive_summary.weak_words.length > 0 ? (
                <View style={{ gap: 6 }} testID="progress-adaptive-weak-words">
                  <AppText variant="label">Words to reinforce</AppText>
                  {o.adaptive_summary.weak_words.map((w) => (
                    <Pressable
                      key={w.word_id}
                      onPress={() => go(`/word/${w.word_id}`)}
                      accessibilityRole="button"
                      accessibilityLabel={`Open ${w.headword} word details`}
                      style={({ pressed }) => [styles.wordRow, { borderRadius: 12, backgroundColor: colors.surfaceSecondary }, pressed && { opacity: 0.8 }]}
                      testID={`adaptive-weak-word-${w.word_id}`}
                    >
                      <View style={{ flex: 1 }}>
                        <AppText variant="bodyStrong">{w.headword}</AppText>
                        <AppText variant="caption" color={colors.muted}>{w.reasons.join(' · ')}</AppText>
                      </View>
                      <Icon name="chevron-right" size={18} color={colors.muted} />
                    </Pressable>
                  ))}
                </View>
              ) : null}
              {o.adaptive_summary.confusion_pairs.length > 0 ? (
                <View style={{ gap: 6 }} testID="progress-adaptive-confusions">
                  <AppText variant="label">Often confused words</AppText>
                  {o.adaptive_summary.confusion_pairs.map((p) => (
                    <Pressable
                      key={`${p.word_a_id}-${p.word_b_id}`}
                      onPress={() => go(p.href)}
                      accessibilityRole="button"
                      accessibilityLabel={`Practise distinguishing ${p.word_a} and ${p.word_b}`}
                      style={({ pressed }) => [styles.wordRow, { borderRadius: 12, backgroundColor: colors.surfaceSecondary }, pressed && { opacity: 0.8 }]}
                      testID={`adaptive-confusion-${p.word_a_id}-${p.word_b_id}`}
                    >
                      <View style={{ flex: 1 }}>
                        <AppText variant="bodyStrong">{`${p.word_a} vs ${p.word_b}`}</AppText>
                        <AppText variant="caption" color={colors.muted}>
                          {`${p.reason}${p.improving === true ? ' · Improving' : ''}`}
                        </AppText>
                      </View>
                      <Icon name="chevron-right" size={18} color={colors.muted} />
                    </Pressable>
                  ))}
                </View>
              ) : null}
              {o.adaptive_summary.recommendations.length > 0 ? (
                <View style={{ gap: 6 }} testID="progress-adaptive-recs">
                  <AppText variant="label">Recommended next practice</AppText>
                  {o.adaptive_summary.recommendations.slice(0, 3).map((rec) => (
                    <Pressable
                      key={rec.kind}
                      onPress={() => rec.href && go(rec.href)}
                      accessibilityRole="button"
                      accessibilityLabel={rec.title}
                      style={({ pressed }) => [styles.wordRow, { borderRadius: 12, backgroundColor: colors.surfaceSecondary }, pressed && { opacity: 0.8 }]}
                      testID={`adaptive-rec-${rec.kind}`}
                    >
                      <View style={{ flex: 1 }}>
                        <AppText variant="bodyStrong">{rec.title}</AppText>
                        <AppText variant="caption" color={colors.muted}>{rec.reason}</AppText>
                        {rec.priority_reason ? (
                          <AppText variant="caption" color={colors.muted}>{rec.priority_reason}</AppText>
                        ) : null}
                      </View>
                      <Icon name="chevron-right" size={18} color={colors.brand} />
                    </Pressable>
                  ))}
                </View>
              ) : null}
            </View>
          )}
        </View>
      ) : null}

      {/* E3. Milestones & Achievements (M1.0) */}
      {o.achievements && o.achievements.length > 0 ? (
        <View style={styles.section} testID="progress-achievements">
          <SectionHeader
            title="Milestones"
            subtitle={o.xp != null ? `${o.xp} XP earned from scored practice` : 'Learning milestones based on verified progress'}
          />
          <View style={{ gap: 10 }}>
            {o.achievements.map((a) => (
              <View key={a.key} style={{ gap: 4 }} testID={`achievement-${a.key}`}>
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flex: 1 }}>
                    <Icon name={a.unlocked ? 'check-circle' : 'circle'} size={18} color={a.unlocked ? colors.success : colors.muted} />
                    <View style={{ flex: 1 }}>
                      <AppText variant="bodyStrong">{a.title}</AppText>
                      <AppText variant="caption" color={colors.muted}>{a.desc}</AppText>
                    </View>
                  </View>
                  <AppText variant="caption" color={a.unlocked ? colors.success : colors.muted}>
                    {a.unlocked ? 'Unlocked' : `${Math.min(a.value, a.goal)}/${a.goal}`}
                  </AppText>
                </View>
                <ProgressBar value={a.progress / 100} height={4} color={a.unlocked ? colors.success : colors.brand} />
              </View>
            ))}
          </View>
        </View>
      ) : null}

      {/* G. Words to strengthen */}
      <View style={styles.section}>
        <SectionHeader title="Words to strengthen" subtitle="Based on recent mistakes, overdue reviews and low mastery" />
        {o.strengthen.length ? (
          <>
            <View style={styles.list} testID="progress-strengthen">
              {o.strengthen.map((w, i) => (
                <Pressable key={w.word_id} onPress={() => go(`/word/${w.word_id}`)} accessibilityRole="button"
                  accessibilityLabel={`${w.headword}. ${w.reasons.join('. ')}`}
                  style={({ pressed }) => [styles.wordRow, i > 0 && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
                  <View style={{ flex: 1 }}>
                    <AppText variant="bodyStrong">{w.headword}</AppText>
                    <AppText variant="caption" color={colors.muted}>{w.reasons.join(' · ')}</AppText>
                  </View>
                  <Icon name="chevron-right" size={20} color={colors.muted} />
                </Pressable>
              ))}
            </View>
            <Button label="Practise these words" icon="play" variant="secondary" onPress={() => go('/session?source=weak')} style={{ marginTop: 12 }} testID="progress-practise-weak" />
          </>
        ) : (
          <AppText variant="body" color={colors.muted} testID="progress-strengthen-empty">No weak words right now. Words you miss will appear here.</AppText>
        )}
      </View>

      {/* E. Levels */}
      <View style={styles.section}>
        <SectionHeader title="By level" subtitle="Words learned at each CEFR level. This shows vocabulary practice, not an official language level." />
        <View style={{ gap: 10 }} testID="progress-levels">
          {o.levels.filter((l) => l.available > 0).map((l) => (
            <CoverageRow key={l.cefr} testID={`progress-level-${l.cefr}`}
              title={`${l.cefr} · ${levelName(l.cefr)}`} subtitle={o.student_level === l.cefr ? 'Your chosen level' : undefined}
              available={l.available} encountered={l.encountered} learned={l.learned} mastered={l.mastered}
              onPress={() => go(`/(tabs)/discover?level=${l.cefr}&t=${Date.now()}`)} />
          ))}
        </View>
      </View>

      {/* F. Topics */}
      <View style={styles.section}>
        <SectionHeader title="By topic" />
        {!o.topics ? (
          <InlineNotice message="Topics are unavailable right now." action={{ label: 'Retry', onPress: () => q.refetch() }} />
        ) : topics.length === 0 ? (
          <AppText variant="body" color={colors.muted}>No topics yet.</AppText>
        ) : (
          <View style={{ gap: 10 }} testID="progress-topics">
            {shownTopics.map((t) => (
              <CoverageRow key={t.slug} testID={`progress-topic-${t.slug}`} title={t.name}
                available={t.available} encountered={t.encountered} learned={t.learned} mastered={t.mastered}
                extra={t.due ? `${t.due} due` : undefined} onPress={() => go(`/topic/${t.slug}`)} />
            ))}
            {topics.length > 4 ? (
              <Pressable onPress={() => setAllTopics((v) => !v)} accessibilityRole="button" style={styles.more} testID="progress-topics-toggle">
                <AppText variant="label" color={colors.brand}>{allTopics ? 'Show fewer' : `Show all ${topics.length} topics`}</AppText>
              </Pressable>
            ) : null}
          </View>
        )}
      </View>

      {/* H. Sessions */}
      <View style={styles.section}>
        <SectionHeader title="Recent sessions" />
        {!o.sessions ? (
          <InlineNotice message="Recent sessions are unavailable right now." action={{ label: 'Retry', onPress: () => q.refetch() }} />
        ) : o.sessions.length === 0 ? (
          <AppText variant="body" color={colors.muted}>Finished sessions will appear here.</AppText>
        ) : (
          <View style={styles.list} testID="progress-sessions">
            {o.sessions.map((s, i) => (
              <View key={i} style={[styles.sessionRow, i > 0 && styles.divider]} accessible
                accessibilityLabel={`${s.label}, ${niceDate(s.date, locale)}, ${s.correct} of ${s.answered} correct`}>
                <View style={{ flex: 1 }}>
                  <AppText variant="bodyStrong">{s.label}</AppText>
                  <AppText variant="caption" color={colors.muted}>
                    {niceDate(s.date, locale)}{s.words != null ? ` · ${s.words} ${s.words === 1 ? 'word' : 'words'}` : ''}{s.minutes ? ` · ${s.minutes} min` : ''}
                  </AppText>
                </View>
                <View style={{ alignItems: 'flex-end' }}>
                  <AppText variant="label">{s.correct} / {s.answered}</AppText>
                  <AppText variant="caption" color={colors.muted}>{s.accuracy != null ? `${s.accuracy}% correct` : ''}</AppText>
                </View>
              </View>
            ))}
          </View>
        )}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: t.layout.minTouch, height: t.layout.minTouch, marginLeft: -12, justifyContent: 'center', alignItems: 'center' },
  section: { marginTop: t.layout.sectionGap },
  next: {
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg,
    borderWidth: 1.5, borderBottomWidth: 3, borderColor: t.colors.border, padding: t.spacing.lg, ...t.shadow.sm,
  },
  list: {
    borderWidth: 1.5, borderColor: t.colors.border, borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceSecondary, overflow: 'hidden',
  },
  wordRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 60, paddingVertical: 10 },
  sessionRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, paddingVertical: 12 },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
  trend: { paddingTop: 12, borderTopWidth: 1, borderTopColor: t.colors.divider },
  trendRow: { flexDirection: 'row', marginTop: 8 },
  more: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center' },
}));
