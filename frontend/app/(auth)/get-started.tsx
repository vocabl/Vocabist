import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { View, Pressable, ScrollView, Switch } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { SearchPicker, type PickerSection } from '@/src/components/SearchPicker';
import { storage } from '@/src/utils/storage';
import { appTranslationStatus, EXPLANATION_LANGUAGES, INTERFACE_LOCALES, resolveLocale, translate, type InterfaceLocale } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { countryName, flagEmoji, popularCountries, searchCountries, sortedCountries, suggestedCountry } from '@/src/i18n/countries';
import { deviceTimeZone } from '@/src/i18n/timezones';
import {
  DAILY_MINUTES, DRAFT_KEY, ENGLISH_VARIANTS, LEARNING_GOALS, newDraft, RECOMMENDED_MINUTES,
  type EnglishVariant, type LearningGoal, type OnboardingDraft,
} from '@/src/i18n/preferences';

const STEPS = ['country', 'language', 'english', 'goals', 'daily', 'notify', 'summary'] as const;
type Step = (typeof STEPS)[number];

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
  const [picker, setPicker] = useState<'country' | 'explanation' | null>(null);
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

  const change = (patch: Partial<OnboardingDraft>) => {
    setDraft((d) => {
      const next = { ...d, ...patch };
      storage.setJSON(DRAFT_KEY, next).catch(() => {});
      return next;
    });
  };

  const current: Step = STEPS[step];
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

  const suggestion = useMemo(() => suggestedCountry(deviceLocales()), []);
  const countrySections = useCallback((q: string): PickerSection[] => {
    const row = (c: { code: string; name: string }) => ({ key: c.code, label: c.name, sublabel: c.code, leading: flagEmoji(c.code) });
    if (q.trim()) return [{ title: '', data: searchCountries(q, loc).map(row) }];
    return [
      { title: t('country.popular'), data: popularCountries(loc).map(row) },
      { title: t('country.all'), data: sortedCountries(loc).map(row) },
    ];
  }, [loc, t]);
  const explanationSections = useCallback((q: string): PickerSection[] => {
    const ql = q.trim().toLowerCase();
    const data = EXPLANATION_LANGUAGES
      .filter((l) => !ql || l.englishName.toLowerCase().includes(ql) || l.nativeName.toLowerCase().includes(ql) || l.code === ql)
      .map((l) => ({ key: l.code, label: l.nativeName, sublabel: l.englishName }));
    return [{ title: '', data }];
  }, []);

  const explanationName = EXPLANATION_LANGUAGES.find((l) => l.code === draft.explanation_language)?.nativeName ?? 'English';
  const canContinue = current !== 'goals' || draft.learning_goals.length > 0;

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]} testID="get-started">
      <View style={styles.top}>
        <Pressable onPress={back} hitSlop={10} accessibilityRole="button" accessibilityLabel={t('common.back')} testID="onb-back">
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <AppText variant="caption" color={colors.muted}>{t('common.stepOf', { current: step + 1, total: STEPS.length })}</AppText>
          <ProgressBar value={(step + 1) / STEPS.length} height={4} style={{ marginTop: 6 }} />
        </View>
      </View>

      <ScrollView contentContainerStyle={[styles.body, { paddingBottom: 24 }]} keyboardShouldPersistTaps="handled">
        {current === 'country' ? (
          <View testID="onb-country">
            <Title title={t('country.title')} subtitle={t('country.subtitle')} />
            <Option
              testID="onb-country-open"
              title={draft.country_code ? countryName(draft.country_code, loc) : t('country.search')}
              leading={draft.country_code ? flagEmoji(draft.country_code) : undefined}
              icon={draft.country_code ? undefined : 'magnify'}
              selected={!!draft.country_code}
              onPress={() => setPicker('country')}
            />
            {!draft.country_code && suggestion ? (
              <Option
                testID="onb-country-suggested"
                title={countryName(suggestion, loc)}
                leading={flagEmoji(suggestion)}
                onPress={() => change({ country_code: suggestion })}
              />
            ) : null}
          </View>
        ) : null}

        {current === 'language' ? (
          <View testID="onb-language">
            <Title title={t('language.title')} />
            <AppText variant="label" style={styles.groupLabel}>{t('language.interface')}</AppText>
            <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('language.interfaceHint')}</AppText>
            {INTERFACE_LOCALES.map((l) => {
              const partial = appTranslationStatus(l.code) === 'partial';
              return (
                <Option
                  key={l.code}
                  testID={`onb-locale-${l.code}`}
                  title={l.nativeName}
                  subtitle={l.code === 'en' ? undefined : partial ? `${l.englishName} · ${translate(DICTIONARIES, l.code, 'language.partial')}` : l.englishName}
                  selected={draft.interface_locale === l.code}
                  onPress={() => change({ interface_locale: l.code as InterfaceLocale })}
                />
              );
            })}
            <AppText variant="label" style={[styles.groupLabel, { marginTop: 20 }]}>{t('language.explanation')}</AppText>
            <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('language.explanationHint')}</AppText>
            <Option testID="onb-explanation-open" title={explanationName} icon="translate" onPress={() => setPicker('explanation')} />
          </View>
        ) : null}

        {current === 'english' ? (
          <View testID="onb-english">
            <Title title={t('english.title')} subtitle={t('english.subtitle')} />
            {ENGLISH_VARIANTS.map((v) => (
              <Option
                key={v}
                testID={`onb-english-${v}`}
                title={t(`english.${v}` as MessageKey)}
                subtitle={t(`english.${v}Desc` as MessageKey)}
                selected={draft.english_variant === v}
                onPress={() => change({ english_variant: v as EnglishVariant })}
              />
            ))}
          </View>
        ) : null}

        {current === 'goals' ? (
          <View testID="onb-goals">
            <Title title={t('goals.title')} subtitle={t('goals.subtitle')} />
            {LEARNING_GOALS.map((g) => {
              const on = draft.learning_goals.includes(g);
              return (
                <Option
                  key={g}
                  testID={`onb-goal-${g}`}
                  title={t(`goal.${g}` as MessageKey)}
                  selected={on}
                  multi
                  onPress={() => change({ learning_goals: on ? draft.learning_goals.filter((x) => x !== g) : [...draft.learning_goals, g as LearningGoal] })}
                />
              );
            })}
          </View>
        ) : null}

        {current === 'daily' ? (
          <View testID="onb-daily">
            <Title title={t('daily.title')} subtitle={t('daily.subtitle')} />
            {DAILY_MINUTES.map((m) => (
              <Option
                key={m}
                testID={`onb-daily-${m}`}
                title={t('daily.minutes', { count: m })}
                badge={m === RECOMMENDED_MINUTES ? t('daily.recommended') : undefined}
                selected={draft.daily_minutes === m}
                onPress={() => change({ daily_minutes: m })}
              />
            ))}
          </View>
        ) : null}

        {current === 'notify' ? (
          <View testID="onb-notify">
            <Title title={t('notify.title')} subtitle={t('notify.subtitle')} />
            {(['daily_reminder', 'review_reminder', 'streak_reminder'] as const).map((k) => (
              <View key={k} style={styles.switchRow}>
                <AppText variant="body" style={{ flex: 1 }}>
                  {t(k === 'daily_reminder' ? 'notify.daily' : k === 'review_reminder' ? 'notify.review' : 'notify.streak')}
                </AppText>
                <Switch
                  testID={`onb-notify-${k}`}
                  value={draft.notifications[k]}
                  onValueChange={(v) => change({ notifications: { ...draft.notifications, [k]: v } })}
                  trackColor={{ true: colors.brand, false: colors.borderStrong }}
                />
              </View>
            ))}
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 12 }}>{t('notify.note')}</AppText>
          </View>
        ) : null}

        {current === 'summary' ? (
          <View testID="onb-summary">
            <Title title={t('summary.title')} subtitle={t('summary.account')} />
            <View style={styles.summary}>
              <SummaryRow label={t('summary.country')} value={draft.country_code ? `${flagEmoji(draft.country_code)}  ${countryName(draft.country_code, loc)}` : t('common.notSet')} />
              <SummaryRow label={t('summary.language')} value={INTERFACE_LOCALES.find((l) => l.code === loc)?.nativeName ?? 'English'} />
              <SummaryRow label={t('summary.english')} value={t(`english.${draft.english_variant}` as MessageKey)} />
              <SummaryRow label={t('summary.goal')} value={draft.learning_goals.length ? t(`goal.${draft.learning_goals[0]}` as MessageKey) + (draft.learning_goals.length > 1 ? ` +${draft.learning_goals.length - 1}` : '') : t('common.notSet')} />
              <SummaryRow label={t('summary.daily')} value={t('daily.minutes', { count: draft.daily_minutes })} last />
            </View>
          </View>
        ) : null}
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
        {current === 'summary' ? (
          <Button testID="onb-start" label={t('summary.start')} onPress={finish} />
        ) : (
          <Button testID="onb-continue" label={t('common.continue')} onPress={next} disabled={!canContinue} />
        )}
        {current === 'country' ? (
          <Pressable onPress={next} style={styles.skip} accessibilityRole="button" testID="onb-skip">
            <AppText variant="label" color={colors.muted}>{t('common.skip')}</AppText>
          </Pressable>
        ) : null}
      </View>

      <SearchPicker
        testID="country-picker"
        visible={picker === 'country'}
        title={t('country.title')}
        placeholder={t('country.search')}
        emptyText={t('common.noMatches')}
        closeLabel={t('common.cancel')}
        sectionsFor={countrySections}
        selectedKey={draft.country_code}
        onSelect={(code) => { change({ country_code: code }); setPicker(null); }}
        onClose={() => setPicker(null)}
      />
      <SearchPicker
        testID="explanation-picker"
        visible={picker === 'explanation'}
        title={t('language.explanation')}
        placeholder={t('common.search')}
        emptyText={t('common.noMatches')}
        closeLabel={t('common.cancel')}
        sectionsFor={explanationSections}
        selectedKey={draft.explanation_language}
        onSelect={(code) => { change({ explanation_language: code }); setPicker(null); }}
        onClose={() => setPicker(null)}
      />
    </View>
  );
}

function Title({ title, subtitle }: { title: string; subtitle?: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ marginBottom: 20 }}>
      <AppText variant="title" accessibilityRole="header">{title}</AppText>
      {subtitle ? <AppText variant="body" color={colors.muted} style={{ marginTop: 6 }}>{subtitle}</AppText> : null}
    </View>
  );
}

function Option({ title, subtitle, selected, onPress, testID, leading, icon, badge, multi }: {
  title: string; subtitle?: string; selected?: boolean; onPress: () => void; testID: string;
  leading?: string; icon?: React.ComponentProps<typeof Icon>['name']; badge?: string; multi?: boolean;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole={multi ? 'checkbox' : 'radio'}
      accessibilityState={multi ? { checked: !!selected } : { selected: !!selected }}
      style={({ pressed }) => [styles.option, selected && styles.optionOn, pressed && { opacity: 0.8 }]}
    >
      {leading ? <AppText size={24}>{leading}</AppText> : icon ? <Icon name={icon} size={22} color={colors.muted} /> : null}
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{title}</AppText>
        {subtitle ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{subtitle}</AppText> : null}
      </View>
      {badge ? <View style={styles.badge}><AppText variant="caption" color={colors.onBrandTertiary}>{badge}</AppText></View> : null}
      {selected ? <Icon name={multi ? 'checkbox-marked' : 'check-circle'} size={22} color={colors.brand} /> : multi ? <Icon name="checkbox-blank-outline" size={22} color={colors.borderStrong} /> : null}
    </Pressable>
  );
}

function SummaryRow({ label, value, last }: { label: string; value: string; last?: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.summaryRow, !last && styles.summaryDivider]}>
      <AppText variant="caption" color={colors.muted} style={{ width: 110 }}>{label}</AppText>
      <AppText variant="bodyStrong" style={{ flex: 1 }}>{value}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  top: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, marginBottom: t.spacing.md },
  body: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md },
  groupLabel: { marginBottom: 2 },
  groupHint: { marginBottom: t.spacing.sm },
  option: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, padding: t.spacing.lg, marginBottom: t.spacing.sm,
    borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  optionOn: { borderColor: t.colors.brand, backgroundColor: t.colors.brandTertiary },
  badge: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, backgroundColor: t.colors.brandTertiary },
  switchRow: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingVertical: t.spacing.md,
    borderBottomWidth: 1, borderBottomColor: t.colors.divider,
  },
  summary: { borderRadius: t.radius.lg, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary, paddingHorizontal: t.spacing.lg },
  summaryRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 14, gap: t.spacing.md },
  summaryDivider: { borderBottomWidth: 1, borderBottomColor: t.colors.divider },
  footer: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md, borderTopWidth: 1, borderTopColor: t.colors.divider, backgroundColor: t.colors.surface },
  skip: { alignItems: 'center', paddingVertical: 12 },
}));
