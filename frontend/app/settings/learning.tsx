import React, { useEffect, useState } from 'react';
import { View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { BackHeader } from '@/src/components/BackHeader';
import { Chip } from '@/src/components/Chip';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import { useEntitlement } from '@/src/hooks/useEntitlement';
import { useLocalDay } from '@/src/hooks/useLocalDay';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { EXPLANATION_LANGUAGES } from '@/src/i18n/core';
import type { MessageKey } from '@/src/i18n/messages/en';
import { dailyMinuteOptions, LEARNING_GOALS } from '@/src/i18n/preferences';
import { getPreferredAccent, setPreferredAccent, type Accent } from '@/src/utils/audio';
import { CEFR_LEVELS, LEVEL_DESCRIPTIONS, LEVEL_NAMES, isCefrLevel } from '@/src/utils/cefr';
import { clientClock, clockQuery } from '@/src/utils/dailyPlan';
import { dailyTarget, goalA11yLabel, goalLabel, goalProgress, homeSummaryKey, type GoalSummary } from '@/src/utils/dailyGoal';

type ProfileData = {
  profile: { daily_minutes?: number; level?: string | null; exam_slug?: string | null };
};

/** Words per day for a time budget: the same rule the daily plan uses. */
const wordsFor = dailyTarget;

function errMsg(e: unknown) {
  if (e instanceof ApiError) return e.network ? "You're offline. Try again when connected." : e.message;
  return 'Something went wrong. Please try again.';
}

/**
 * Learning preferences: level, daily goal, learning goals, exam, explanation language and
 * pronunciation audio. Level and daily goal are saved on the profile (as Profile did before);
 * goals and the explanation language are account preferences; the accent stays on this device.
 */
export default function LearningSettings() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const ent = useEntitlement();
  const { prefs, t, update } = usePreferences();

  const profQ = useQuery({ queryKey: ['profile'], queryFn: () => api<ProfileData>('/profile') });
  const day = useLocalDay();
  const sumQ = useQuery({ queryKey: homeSummaryKey(clientClock(), day), queryFn: () => api<GoalSummary>(`/home/summary?${clockQuery()}`) });
  const prof = profQ.data?.profile;

  const [accent, setAccent] = useState<Accent>('us');
  useEffect(() => { getPreferredAccent().then(setAccent); }, []);

  const [saving, setSaving] = useState<string | null>(null);
  const save = async (field: string, body: Record<string, unknown>, ok: string) => {
    setSaving(field);
    try {
      await api('/profile', { method: 'PATCH', body });
      await qc.invalidateQueries({ queryKey: ['profile'] });
      for (const k of ['home-summary', 'mission', 'plan-today', 'practice-overview', 'discover-overview', 'progress-overview']) qc.invalidateQueries({ queryKey: [k] });
      toast.show(ok, 'success');
    } catch (e) {
      toast.show(errMsg(e), 'error');
    } finally {
      setSaving(null);
    }
  };
  const saveGoals = async (goals: typeof prefs.learning_goals) => {
    try {
      await update({ learning_goals: goals });
    } catch (e) {
      toast.show(errMsg(e), 'error');
    }
  };

  const minutes = prof?.daily_minutes ?? 10;
  const goal = sumQ.data ? goalProgress(sumQ.data) : null;
  const newCap = ent.limits?.daily_new_words;
  const storedLevel = prof?.level;
  const level = isCefrLevel(storedLevel) ? storedLevel : null;

  return (
    <Screen testID="settings-learning-screen">
      <BackHeader title="Learning preferences" subtitle="What you learn and how much each day." testID="settings-learning-title" />

      {profQ.isLoading ? <Skeleton height={220} rounded={16} /> : profQ.isError ? (
        <InlineNotice message="Couldn't load your settings." action={{ label: 'Retry', onPress: () => profQ.refetch() }} />
      ) : (
        <>
          {/* Level */}
          <SectionHeader title="Your level" />
          <View style={styles.wrap} testID="pref-level">
            {CEFR_LEVELS.map((l) => (
              <Chip key={l} label={l} selected={level === l} accessibilityLabel={`${l}, ${LEVEL_NAMES[l]}`}
                onPress={() => l !== level && save('level', { level: l }, 'Level updated')} testID={`level-${l}`} />
            ))}
          </View>
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }} testID="level-description">
            {level ? `${LEVEL_NAMES[level]}: ${LEVEL_DESCRIPTIONS[level]}` : 'Used to choose new words for you.'}
          </AppText>

          {/* Daily goal */}
          <View style={styles.section} testID="profile-goal">
            <SectionHeader title="Daily goal" />
            {goal ? (
              <>
                <AppText variant="bodyStrong">{goalLabel(goal)}</AppText>
                <ProgressBar value={goal.fraction} style={{ marginTop: 8 }} accessibilityLabel={goalA11yLabel(goal)} />
              </>
            ) : null}
            <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Time each day</AppText>
            <View style={styles.wrap}>
              {dailyMinuteOptions(minutes).map((m) => (
                <Chip key={m} label={`${m} min`} selected={minutes === m} accessibilityLabel={`${m} minutes, about ${wordsFor(m)} words`}
                  onPress={() => m !== minutes && save('minutes', { daily_minutes: m }, 'Daily goal updated')} testID={`goal-${m}`} />
              ))}
            </View>
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }}>
              {minutes} minutes plans about {wordsFor(minutes)} words a day: reviews that are due come first, then new words.
              {newCap && newCap < 1000 ? ` Your plan includes up to ${newCap} new words a day.` : ''}
            </AppText>
            {saving ? <AppText variant="caption" color={colors.muted} accessibilityLiveRegion="polite">Saving…</AppText> : null}
          </View>

          {/* Goals (the same choices as sign-up) */}
          <View style={styles.section}>
            <SectionHeader title="Your goals" subtitle="Optional. Choose any that fit." />
            <View style={styles.wrap} testID="pref-goals">
              {LEARNING_GOALS.map((g) => {
                const on = prefs.learning_goals.includes(g);
                return (
                  <Chip key={g} label={t(`goal.${g}` as MessageKey)} selected={on} testID={`settings-goal-${g}`}
                    onPress={() => saveGoals(on ? prefs.learning_goals.filter((x) => x !== g) : [...prefs.learning_goals, g])} />
                );
              })}
            </View>
            <ListRow icon="school-outline" tone="neutral" title="Exam goal" subtitle={prof?.exam_slug ? prof.exam_slug.toUpperCase() : 'Not set'}
              onPress={() => router.push('/exams' as Href)} style={{ marginTop: 14 }} testID="pref-exam" />
          </View>

          {/* Explanations and audio */}
          <View style={styles.section}>
            <SectionHeader title="Explanations and audio" />
            {/* One setting, saved on the server: the same "Explain meanings in" as in Language & region. */}
            <ListRow icon="translate" tone="neutral" title="Explain meanings in"
              subtitle={EXPLANATION_LANGUAGES.find((l) => l.code === prefs.explanation_language)?.englishName ?? 'English'}
              onPress={() => router.push('/preferences?section=region' as Href)} testID="pref-language" />
            <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Pronunciation audio</AppText>
            <View style={styles.wrap} testID="pref-accent">
              <Chip label="American (US)" selected={accent === 'us'} onPress={() => { setAccent('us'); setPreferredAccent('us'); }} testID="accent-us" />
              <Chip label="British (UK)" selected={accent === 'uk'} onPress={() => { setAccent('uk'); setPreferredAccent('uk'); }} testID="accent-uk" />
            </View>
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
              Saved on this device. Recordings use this accent when one exists for the word. Choosing American or British
              English in Language & region sets it too.
            </AppText>
          </View>
        </>
      )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  section: { marginTop: t.layout.sectionGap },
  sub: { marginTop: 18, marginBottom: 10 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
}));
