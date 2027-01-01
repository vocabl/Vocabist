import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, View, Pressable } from 'react-native';
import { useRouter } from 'expo-router';
import { useQueryClient } from '@tanstack/react-query';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { RamanMascot } from '@/src/components/raman/RamanMascot';
import { storage } from '@/src/utils/storage';
import { useAuth } from '@/src/auth/AuthContext';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';
import { EXPLANATION_LANGUAGES, translate } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { suggestedCountryDetail } from '@/src/i18n/countries';
import { deviceTimeZone, zoneLabel } from '@/src/i18n/timezones';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import {
  DRAFT_KEY, draftToOnboardingBody, estimatedWordsPerDay, newDraft, ONBOARDING_STAGES, usableDraft,
  type OnboardingDraft,
} from '@/src/i18n/preferences';
import { LEVEL_NAMES } from '@/src/utils/cefr';
import { OnboardingStages, type OnboardingChoices } from '@/src/components/onboarding/OnboardingStages';

function deviceLocales(): string[] {
  try {
    return [Intl.DateTimeFormat().resolvedOptions().locale];
  } catch {
    return [];
  }
}

/**
 * Onboarding for a signed-in account that has not finished it (user.onboarded false; see
 * src/startup/startup.ts routeFor). Choices made before sign-up (app/(auth)/get-started.tsx) are
 * applied once, without asking again. Otherwise, for example after a first Google sign-in, the
 * same three stages are shown and sent in the same form (draftToOnboardingBody).
 * Once saved, shows a compact Raman welcome & plan summary before entering Home.
 */
export default function Onboarding() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const { user, refresh } = useAuth();
  const toast = useToast();
  const { prefs, reload: reloadPrefs } = usePreferences();

  const tz = useMemo(() => deviceTimeZone(), []);
  const suggestion = useMemo(() => suggestedCountryDetail(deviceLocales(), tz), [tz]);

  const [step, setStep] = useState(0);
  const [choices, setChoices] = useState<OnboardingDraft>(() => ({
    ...newDraft(prefs.interface_locale, tz),
    explanation_language: prefs.explanation_language,
    english_variant: prefs.english_variant,
    country_code: prefs.country_code,
    learning_goals: prefs.learning_goals,
  }));
  const [saving, setSaving] = useState(false);
  const [applyingDraft, setApplyingDraft] = useState(true);
  const [completedPlan, setCompletedPlan] = useState<OnboardingDraft | null>(null);
  const [enteringHome, setEnteringHome] = useState(false);
  const loc = choices.interface_locale;
  const t = useCallback((k: MessageKey, p?: Record<string, string | number>) => translate(DICTIONARIES, loc, k, p), [loc]);

  const syncAfterSave = useCallback(async () => {
    await Promise.allSettled([
      reloadPrefs(),
      qc.invalidateQueries({ queryKey: ['profile'] }),
      qc.invalidateQueries({ queryKey: ['home-summary'] }),
      qc.invalidateQueries({ queryKey: ['mission'] }),
      qc.invalidateQueries({ queryKey: ['daily-plan'] }),
      qc.invalidateQueries({ queryKey: ['home-next'] }),
    ]);
  }, [reloadPrefs, qc]);

  useEffect(() => {
    let alive = true;
    (async () => {
      const draft = await storage.getJSON(DRAFT_KEY).catch(() => null);
      if (!usableDraft(draft)) {
        if (alive) setApplyingDraft(false);
        return;
      }
      try {
        const applied: OnboardingDraft = { ...draft, timezone: draft.timezone ?? tz };
        await api('/onboarding', { method: 'POST', body: draftToOnboardingBody(draft) });
        await storage.removeItem(DRAFT_KEY).catch(() => {});
        await syncAfterSave();
        if (alive) {
          setChoices(applied);
          setCompletedPlan(applied);
          setApplyingDraft(false);
        }
      } catch {
        // Keep the draft; let the student finish here instead.
        if (alive) {
          setChoices({ ...draft, completed_at: null });
          setApplyingDraft(false);
        }
      }
    })();
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const stage = ONBOARDING_STAGES[step];
  const last = step === ONBOARDING_STAGES.length - 1;
  const stageLabels: Record<(typeof ONBOARDING_STAGES)[number], string> = {
    english: t('onb.english.title'),
    goals: t('onb.goals.title'),
    routine: t('onb.routine.title'),
  };

  const finish = async () => {
    setSaving(true);
    try {
      const completed: OnboardingDraft = { ...choices, timezone: tz, completed_at: Date.now() };
      const body = draftToOnboardingBody({ ...choices, timezone: tz, completed_at: completed.completed_at });
      try {
        await api('/onboarding', { method: 'POST', body });
      } catch (e) {
        // Choices rejected (e.g. an option this server no longer supports): finish without them.
        if (!(e instanceof ApiError) || e.status !== 422) throw e;
        await api('/onboarding', { method: 'POST', body: { reason: body.reason, level: body.level, daily_minutes: body.daily_minutes } });
      }
      await storage.removeItem(DRAFT_KEY).catch(() => {});
      await syncAfterSave();
      setCompletedPlan(completed);
    } catch {
      // Persist choices so a retry or restart never discards selections.
      await storage.setJSON(DRAFT_KEY, { ...choices, timezone: tz, step }).catch(() => {});
      toast.show('Could not save right now. Your choices are kept — please try again.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const enterHome = async () => {
    if (enteringHome) return;
    setEnteringHome(true);
    try {
      await refresh();
      router.replace('/(tabs)/home');
    } finally {
      setEnteringHome(false);
    }
  };

  const back = () => {
    if (step === 0) {
      if (router.canGoBack()) router.back();
    } else setStep((s) => s - 1);
  };

  if (applyingDraft) {
    return (
      <View style={[styles.container, styles.applying]} testID="onboarding-applying">
        <View style={styles.applyingCard}>
          <ActivityIndicator color={colors.brand} size="small" />
          <AppText variant="editorial" style={{ marginTop: 14, textAlign: 'center' }}>Personalising your plan</AppText>
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 4, textAlign: 'center' }}>
            Applying your preferences and preparing your first session…
          </AppText>
        </View>
      </View>
    );
  }

  if (completedPlan) {
    const levelCode = completedPlan.level ?? 'B1';
    const explanationName = EXPLANATION_LANGUAGES.find((l) => l.code === completedPlan.explanation_language)?.nativeName ?? 'English';
    const goalText = completedPlan.learning_goals.length
      ? completedPlan.learning_goals.map((g) => t(`goal.${g}` as MessageKey)).join(', ')
      : 'General vocabulary';
    const tzText = completedPlan.timezone ? zoneLabel(completedPlan.timezone) : 'Device time zone';
    const firstName = (user?.name || '').trim().split(/\s+/)[0];

    return (
      <View style={[styles.container, { paddingTop: insets.top + 16 }]} testID="onboarding-welcome">
        <ScrollView contentContainerStyle={[styles.welcomeScroll, { paddingBottom: insets.bottom + 24 }]} showsVerticalScrollIndicator={false}>
          <View style={styles.welcomeHero}>
            <RamanMascot size={78} state="greeting" accessibilityLabel="Raman welcomes you" testID="onboarding-raman-mascot" />
            <AppText variant="display" style={styles.welcomeTitle} accessibilityRole="header">
              {firstName ? `Welcome, ${firstName}!` : 'Welcome!'}
            </AppText>
            <AppText variant="body" color={colors.muted} style={styles.welcomeCopy}>
              Let&apos;s build your vocabulary one word at a time.
            </AppText>
          </View>

          <View style={styles.welcomeCard} testID="onboarding-welcome-summary">
            <AppText variant="overline" color={colors.brand} style={styles.welcomeEyebrow}>
              Your personalised plan
            </AppText>
            <WelcomeRow label={t('onb.level')} value={`${levelCode} · ${LEVEL_NAMES[levelCode]}`} />
            <WelcomeRow label={t('onb.variety')} value={t(`english.${completedPlan.english_variant}` as MessageKey)} />
            <WelcomeRow label={t('language.explanation')} value={explanationName} />
            <WelcomeRow label={t('summary.goal')} value={goalText} />
            <WelcomeRow
              label={t('summary.daily')}
              value={`${t('daily.minutes', { count: completedPlan.daily_minutes })} · ~${estimatedWordsPerDay(completedPlan.daily_minutes)} words/day (reviews + new)`}
            />
            <WelcomeRow label="Time zone" value={tzText} last />
          </View>

          <View style={styles.welcomeNote}>
            <Icon name="information-outline" size={16} color={colors.accent} />
            <AppText variant="caption" color={colors.muted} style={{ flex: 1, lineHeight: 18 }}>
              Your account is ready to use right away. Reviews that are due come first each day, followed by new words matched to your level and goals. You can update any preference later in Settings.
            </AppText>
          </View>

          <Button
            testID="onboarding-enter-home"
            label={t('onb.startLearning')}
            icon="arrow-right"
            loading={enteringHome}
            loadingLabel="Opening Home…"
            onPress={enterHome}
            style={{ marginTop: 20 }}
          />
        </ScrollView>
      </View>
    );
  }

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]} testID="onboarding">
      <View style={styles.top}>
        <Pressable
          testID="onboarding-back"
          onPress={back}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={t('common.back')}
          style={({ pressed }) => [styles.backBtn, pressed && { opacity: 0.7 }]}
        >
          <Icon name="chevron-left" size={24} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <View style={styles.stepMeta}>
            <AppText variant="label" color={colors.onSurface}>{stageLabels[stage]}</AppText>
            <AppText variant="caption" color={colors.brand} weight="semibold">{t('common.stepOf', { current: step + 1, total: ONBOARDING_STAGES.length })}</AppText>
          </View>
          <View
            style={styles.segments}
            accessibilityRole="progressbar"
            accessibilityLabel={t('common.stepOf', { current: step + 1, total: ONBOARDING_STAGES.length })}
            accessibilityValue={{ min: 1, max: ONBOARDING_STAGES.length, now: step + 1 }}
          >
            {ONBOARDING_STAGES.map((s, idx) => (
              <View
                key={s}
                style={[
                  styles.segmentDot,
                  idx < step && styles.segmentDotOn,
                  idx === step && styles.segmentDotCurrent,
                ]}
              />
            ))}
          </View>
        </View>
      </View>

      <ScrollView resetKey={step} contentContainerStyle={styles.body} showsVerticalScrollIndicator={false} keyboardShouldPersistTaps="handled">
        <OnboardingStages stage={stage} value={choices} t={t}
          suggestedCountry={suggestion?.code ?? null} suggestionSource={suggestion?.source ?? null} timeZone={choices.timezone ?? tz}
          onChange={(patch: Partial<OnboardingChoices>) => setChoices((c) => ({ ...c, ...patch }))} />
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
        {last ? (
          <Button
            testID="onboarding-next"
            label={t('onb.startLearning')}
            icon="arrow-right"
            onPress={finish}
            loading={saving}
            loadingLabel="Saving your plan…"
          />
        ) : (
          <Button testID="onboarding-next" label={t('common.continue')} onPress={() => setStep((s) => s + 1)} />
        )}
        {stage === 'goals' && choices.learning_goals.length === 0 ? (
          <Pressable onPress={() => setStep((s) => s + 1)} style={styles.skip} accessibilityRole="button" testID="onboarding-skip">
            <AppText variant="label" color={colors.muted}>{t('common.skip')}</AppText>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

function WelcomeRow({ label, value, last }: { label: string; value: string; last?: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.welcomeRow, !last && styles.welcomeRowBorder]}>
      <AppText variant="caption" color={colors.muted} style={{ flex: 0.9 }}>{label}</AppText>
      <AppText variant="label" color={colors.onSurface} style={{ flex: 1.3, textAlign: 'right' }}>{value}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  applying: { alignItems: 'center', justifyContent: 'center', paddingHorizontal: t.spacing.xl },
  applyingCard: {
    alignItems: 'center',
    paddingVertical: t.spacing.xl,
    paddingHorizontal: t.spacing.xl,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    borderBottomWidth: 3,
    backgroundColor: t.colors.surfaceSecondary,
    width: '100%',
    maxWidth: 340,
  },
  welcomeScroll: {
    paddingHorizontal: t.layout.screenPadding,
    paddingTop: t.spacing.lg,
    flexGrow: 1,
    justifyContent: 'center',
  },
  welcomeHero: { alignItems: 'center', marginBottom: t.spacing.xl },
  welcomeTitle: { marginTop: t.spacing.md, textAlign: 'center' },
  welcomeCopy: { marginTop: 6, textAlign: 'center', lineHeight: 22 },
  welcomeCard: {
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    padding: t.spacing.lg,
  },
  welcomeEyebrow: { textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: t.spacing.sm },
  welcomeRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingVertical: 10 },
  welcomeRowBorder: { borderBottomWidth: 1, borderBottomColor: t.colors.divider },
  welcomeNote: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
    paddingHorizontal: 4,
  },
  top: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    paddingHorizontal: t.spacing.lg,
    paddingBottom: t.spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: t.colors.divider,
    backgroundColor: t.colors.surfaceSecondary,
  },
  backBtn: {
    width: t.layout.minTouch,
    height: t.layout.minTouch,
    borderRadius: t.radius.pill,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    backgroundColor: t.colors.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepMeta: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: t.spacing.sm },
  segments: { flexDirection: 'row', gap: 6, marginTop: 8 },
  segmentDot: { flex: 1, height: 6, borderRadius: 3, backgroundColor: t.colors.track },
  segmentDotOn: { backgroundColor: t.colors.brandSecondary },
  segmentDotCurrent: { backgroundColor: t.colors.brand },
  body: { paddingHorizontal: t.layout.screenPadding, paddingTop: t.spacing.lg, paddingBottom: t.spacing.xl },
  footer: {
    paddingHorizontal: t.layout.screenPadding,
    paddingTop: t.spacing.md,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
    backgroundColor: t.colors.surfaceSecondary,
  },
  skip: { alignItems: 'center', paddingVertical: 12, minHeight: t.layout.minTouch, justifyContent: 'center' },
}));
