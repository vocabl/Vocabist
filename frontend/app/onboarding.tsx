import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, View, Pressable } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { storage } from '@/src/utils/storage';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { useAuth } from '@/src/auth/AuthContext';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';
import { translate } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { suggestedCountry } from '@/src/i18n/countries';
import { deviceTimeZone } from '@/src/i18n/timezones';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { DRAFT_KEY, draftToOnboardingBody, newDraft, ONBOARDING_STAGES, usableDraft, type OnboardingDraft } from '@/src/i18n/preferences';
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
 * same three stages are shown and sent in the same form (draftToOnboardingBody), so there is one
 * set of questions and one way onboarding is recorded.
 */
export default function Onboarding() {
  const styles = useStyles();
  const { colors } = useTheme();
  const reducedMotion = useReducedMotion();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { refresh } = useAuth();
  const toast = useToast();
  const { prefs } = usePreferences();

  const [step, setStep] = useState(0);
  const [choices, setChoices] = useState<OnboardingDraft>(() => ({
    ...newDraft(prefs.interface_locale, deviceTimeZone()),
    explanation_language: prefs.explanation_language,
    english_variant: prefs.english_variant,
    country_code: prefs.country_code,
    learning_goals: prefs.learning_goals,
  }));
  const [saving, setSaving] = useState(false);
  // Choices made before sign-up: applied once, without asking again.
  const [applyingDraft, setApplyingDraft] = useState(true);
  const loc = choices.interface_locale;
  const t = useCallback((k: MessageKey, p?: Record<string, string | number>) => translate(DICTIONARIES, loc, k, p), [loc]);

  useEffect(() => {
    let alive = true;
    (async () => {
      const draft = await storage.getJSON(DRAFT_KEY).catch(() => null);
      if (!usableDraft(draft)) {
        if (alive) setApplyingDraft(false);
        return;
      }
      try {
        await api('/onboarding', { method: 'POST', body: draftToOnboardingBody(draft) });
        await storage.removeItem(DRAFT_KEY).catch(() => {});
        await refresh();
        router.replace('/(tabs)/home');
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

  const finish = async () => {
    setSaving(true);
    try {
      const body = draftToOnboardingBody({ ...choices, timezone: deviceTimeZone(), completed_at: Date.now() });
      try {
        await api('/onboarding', { method: 'POST', body });
      } catch (e) {
        // Choices rejected (e.g. an option this server no longer supports): finish without them.
        if (!(e instanceof ApiError) || e.status !== 422) throw e;
        await api('/onboarding', { method: 'POST', body: { reason: body.reason, level: body.level, daily_minutes: body.daily_minutes } });
      }
      await storage.removeItem(DRAFT_KEY).catch(() => {});
      await refresh();
      router.replace('/(tabs)/home');
    } catch {
      toast.show('Could not save. Try again.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const back = () => {
    if (step === 0) {
      if (router.canGoBack()) router.back();
    } else setStep((s) => s - 1);
  };

  if (applyingDraft) {
    return (
      <View style={[styles.container, { paddingTop: insets.top + 8, alignItems: 'center', justifyContent: 'center' }]} testID="onboarding-applying">
        <ActivityIndicator color={colors.brand} />
        <AppText variant="body" color={colors.muted} style={{ marginTop: 12 }}>Setting up your plan…</AppText>
      </View>
    );
  }

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]} testID="onboarding">
      <View style={styles.top}>
        <Pressable testID="onboarding-back" onPress={back} hitSlop={10} accessibilityRole="button" accessibilityLabel={t('common.back')}>
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <AppText variant="caption" color={colors.muted}>{t('common.stepOf', { current: step + 1, total: ONBOARDING_STAGES.length })}</AppText>
          <ProgressBar value={(step + 1) / ONBOARDING_STAGES.length} height={5} style={{ marginTop: 6 }} />
        </View>
      </View>

      <ScrollView resetKey={step} contentContainerStyle={styles.body} showsVerticalScrollIndicator={false} keyboardShouldPersistTaps="handled">
        <Animated.View key={step} entering={reducedMotion ? undefined : FadeIn.duration(200)}>
          <OnboardingStages stage={stage} value={choices} t={t} suggestedCountry={suggestedCountry(deviceLocales())}
            onChange={(patch: Partial<OnboardingChoices>) => setChoices((c) => ({ ...c, ...patch }))} />
        </Animated.View>
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
        {last ? (
          <Button testID="onboarding-next" variant="accent" icon="check" label={t('onb.startLearning')} onPress={finish} loading={saving} />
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

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  top: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, marginBottom: t.spacing.md },
  body: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md, paddingBottom: t.spacing.xl },
  footer: {
    paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md, borderTopWidth: 1, borderTopColor: t.colors.divider,
    backgroundColor: t.colors.surface, ...t.shadow.md,
  },
  skip: { alignItems: 'center', paddingVertical: 12 },
}));
