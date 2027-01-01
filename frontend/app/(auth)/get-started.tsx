import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { storage } from '@/src/utils/storage';
import { resolveLocale, translate } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { suggestedCountryDetail } from '@/src/i18n/countries';
import { deviceTimeZone } from '@/src/i18n/timezones';
import { DRAFT_KEY, newDraft, ONBOARDING_STAGES, type OnboardingDraft } from '@/src/i18n/preferences';
import { OnboardingStages, type OnboardingChoices } from '@/src/components/onboarding/OnboardingStages';
import { ScrollView } from '@/src/components/Scrollable';

// Three stages: Your English, Your goals, Your routine (src/components/onboarding/OnboardingStages.tsx).
// No reminders step: reminders are not implemented yet (Phase 7.2).
const STEPS = ONBOARDING_STAGES;

function deviceLocales(): string[] {
  try {
    return [Intl.DateTimeFormat().resolvedOptions().locale];
  } catch {
    return [];
  }
}

/** First-launch onboarding (before sign-up). Choices are kept on this device and applied after the account is created. */
export default function GetStarted() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const [draft, setDraft] = useState<OnboardingDraft>(() =>
    newDraft(resolveLocale(null, deviceLocales()), deviceTimeZone()));
  const [step, setStep] = useState(0);
  const loc = draft.interface_locale;
  const t = useCallback((k: MessageKey, p?: Record<string, string | number>) => translate(DICTIONARIES, loc, k, p), [loc]);

  // Resume a draft left part-way (app closed during onboarding).
  useEffect(() => {
    storage.getJSON<OnboardingDraft>(DRAFT_KEY).then((d) => {
      if (d && d.version === 2 && !d.completed_at) {
        setDraft({ ...newDraft(), ...d, timezone: deviceTimeZone() });
        if (typeof d.step === 'number') setStep(Math.max(0, Math.min(d.step, STEPS.length - 1)));
      }
    }).catch(() => {});
  }, []);

  const change = (patch: Partial<OnboardingChoices>) => {
    setDraft((d) => {
      const next = { ...d, ...patch };
      storage.setJSON(DRAFT_KEY, next).catch(() => {});
      return next;
    });
  };

  const current = STEPS[step];
  const last = step === STEPS.length - 1;
  const goTo = (s: number) => {
    setStep(s);
    setDraft((d) => {
      const nextDraft = { ...d, step: s };
      storage.setJSON(DRAFT_KEY, nextDraft).catch(() => {});
      return nextDraft;
    });
  };
  const next = () => goTo(Math.min(step + 1, STEPS.length - 1));
  const back = () => (step === 0 ? (router.canGoBack() ? router.back() : router.replace('/(auth)/welcome' as Href)) : goTo(step - 1));

  const finish = async () => {
    const done = { ...draft, timezone: deviceTimeZone(), completed_at: Date.now() };
    await storage.setJSON(DRAFT_KEY, done).catch(() => {});
    router.push('/(auth)/register' as Href);
  };

  const tz = useMemo(() => deviceTimeZone(), []);
  const suggestion = useMemo(() => suggestedCountryDetail(deviceLocales(), tz), [tz]);
  const stageLabels: Record<(typeof STEPS)[number], string> = {
    english: t('onb.english.title'),
    goals: t('onb.goals.title'),
    routine: t('onb.routine.title'),
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]} testID="get-started">
      <View style={styles.top}>
        <Pressable
          onPress={back}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={t('common.back')}
          testID="onb-back"
          style={({ pressed }) => [styles.backBtn, pressed && { opacity: 0.7 }]}
        >
          <Icon name="chevron-left" size={24} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <View style={styles.stepMeta}>
            <AppText variant="label" color={colors.onSurface}>{stageLabels[current]}</AppText>
            <AppText variant="caption" color={colors.brand} weight="semibold">{t('common.stepOf', { current: step + 1, total: STEPS.length })}</AppText>
          </View>
          <View
            style={styles.segments}
            accessibilityRole="progressbar"
            accessibilityLabel={t('common.stepOf', { current: step + 1, total: STEPS.length })}
            accessibilityValue={{ min: 1, max: STEPS.length, now: step + 1 }}
          >
            {STEPS.map((s, idx) => (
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

      <ScrollView resetKey={step} contentContainerStyle={[styles.body, { paddingBottom: 28 }]} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
        <OnboardingStages stage={current} value={draft} onChange={change} t={t}
          suggestedCountry={suggestion?.code ?? null} suggestionSource={suggestion?.source ?? null} timeZone={draft.timezone ?? tz} />
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
        {last ? (
          <>
            <AppText variant="caption" color={colors.muted} style={styles.reassure}>
              Free account · Your choices are saved automatically
            </AppText>
            <Button testID="onb-start" label={t('onb.createAccount')} icon="arrow-right" onPress={finish} />
          </>
        ) : (
          <Button testID="onb-continue" label={t('common.continue')} onPress={next} />
        )}
        {current === 'goals' && draft.learning_goals.length === 0 ? (
          <Pressable onPress={next} style={styles.skip} accessibilityRole="button" testID="onb-skip">
            <AppText variant="label" color={colors.muted}>{t('common.skip')}</AppText>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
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
  body: { paddingHorizontal: t.layout.screenPadding, paddingTop: t.spacing.lg },
  footer: {
    paddingHorizontal: t.layout.screenPadding,
    paddingTop: t.spacing.md,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
    backgroundColor: t.colors.surfaceSecondary,
  },
  reassure: { textAlign: 'center', marginBottom: t.spacing.sm },
  skip: { alignItems: 'center', paddingVertical: 12, minHeight: t.layout.minTouch, justifyContent: 'center' },
}));
