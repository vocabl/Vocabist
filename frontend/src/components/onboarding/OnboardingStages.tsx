/**
 * The three onboarding stages, shared by both entry points so there is one set of questions:
 *   app/(auth)/get-started.tsx  before sign-up (choices kept on the device as a draft)
 *   app/onboarding.tsx          after sign-up when no draft exists (e.g. a new Google account)
 * Stage 1 "Your English": level, English variety, explanation language, app language, country.
 * Stage 2 "Your goals": any number, optional.
 * Stage 3 "Your routine": daily time, with the estimated words a day.
 * Every question has a default or is optional, so each stage can be passed in one tap.
 */
import React, { useCallback, useMemo, useState } from 'react';
import { View, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { SearchPicker, type PickerSection } from '@/src/components/SearchPicker';
import { appTranslationStatus, EXPLANATION_LANGUAGES, INTERFACE_LOCALES, translate, type InterfaceLocale } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { countryName, flagEmoji, popularCountries, searchCountries, sortedCountries } from '@/src/i18n/countries';
import {
  DAILY_MINUTES, ENGLISH_VARIANTS, estimatedWordsPerDay, ONBOARDING_GOAL_ORDER, RECOMMENDED_MINUTES,
  type EnglishVariant, type LearningGoal, type OnboardingLevel, type OnboardingStage,
} from '@/src/i18n/preferences';
import { CEFR_LEVELS, LEVEL_DESCRIPTIONS, LEVEL_NAMES } from '@/src/utils/cefr';

export type OnboardingChoices = {
  level?: OnboardingLevel | null;
  english_variant: EnglishVariant;
  explanation_language: string;
  interface_locale: InterfaceLocale;
  country_code: string | null;
  learning_goals: LearningGoal[];
  daily_minutes: number;
};

type T = (k: MessageKey, p?: Record<string, string | number>) => string;

export function OnboardingStages({ stage, value, onChange, t, suggestedCountry, showLanguageAndCountry = true }: {
  stage: OnboardingStage;
  value: OnboardingChoices;
  onChange: (patch: Partial<OnboardingChoices>) => void;
  t: T;
  /** Country suggested from the device locale; one tap to accept, never applied silently. */
  suggestedCountry?: string | null;
  /** The app language and country are already set for signed-in learners who came through sign-up. */
  showLanguageAndCountry?: boolean;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [picker, setPicker] = useState<'country' | 'explanation' | 'locale' | null>(null);
  const loc = value.interface_locale;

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
    return [{ title: '', data: EXPLANATION_LANGUAGES
      .filter((l) => !ql || l.englishName.toLowerCase().includes(ql) || l.nativeName.toLowerCase().includes(ql) || l.code === ql)
      .map((l) => ({ key: l.code, label: l.nativeName, sublabel: l.englishName })) }];
  }, []);
  const localeSections = useCallback((): PickerSection[] => [{ title: '', data: INTERFACE_LOCALES.map((l) => ({
    key: l.code, label: l.nativeName,
    sublabel: l.code === 'en' ? l.englishName : appTranslationStatus(l.code) === 'partial'
      ? `${l.englishName} · ${translate(DICTIONARIES, l.code, 'language.partial')}` : l.englishName,
  })) }], []);

  const explanationName = EXPLANATION_LANGUAGES.find((l) => l.code === value.explanation_language)?.nativeName ?? 'English';
  const localeName = useMemo(() => {
    const l = INTERFACE_LOCALES.find((x) => x.code === loc);
    if (!l) return 'English';
    return appTranslationStatus(l.code) === 'partial' ? `${l.nativeName} · ${t('language.partial')}` : l.nativeName;
  }, [loc, t]);

  return (
    <View>
      {stage === 'english' ? (
        <View testID="onb-english">
          <Title title={t('onb.english.title')} subtitle={t('onb.english.subtitle')} />

          <AppText variant="label" style={styles.groupLabel}>{t('onb.level')}</AppText>
          <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('onb.levelHint')}</AppText>
          {CEFR_LEVELS.map((lv) => (
            <Option key={lv} testID={`onb-level-${lv}`} code={lv} title={LEVEL_NAMES[lv]} subtitle={LEVEL_DESCRIPTIONS[lv]}
              selected={value.level === lv} onPress={() => onChange({ level: lv })} />
          ))}
          <Option testID="onb-level-notsure" code="?" title={t('onb.notSure')} selected={value.level == null}
            onPress={() => onChange({ level: null })} />

          <AppText variant="label" style={[styles.groupLabel, styles.gap]}>{t('onb.variety')}</AppText>
          <View style={styles.chips}>
            {ENGLISH_VARIANTS.map((v) => (
              <Chip key={v} label={t(`english.${v}` as MessageKey)} selected={value.english_variant === v}
                onPress={() => onChange({ english_variant: v as EnglishVariant })} testID={`onb-english-${v}`} />
            ))}
          </View>
          <AppText variant="caption" color={colors.muted} style={styles.hint}>{t(`english.${value.english_variant}Desc` as MessageKey)}</AppText>

          <AppText variant="label" style={[styles.groupLabel, styles.gap]}>{t('language.explanation')}</AppText>
          <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('language.explanationHint')}</AppText>
          <Row testID="onb-explanation-open" icon="translate" title={explanationName} onPress={() => setPicker('explanation')} />

          {showLanguageAndCountry ? (
            <>
              <AppText variant="label" style={[styles.groupLabel, styles.gap]}>{t('language.interface')}</AppText>
              <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('language.interfaceHint')}</AppText>
              <Row testID="onb-locale-open" icon="cellphone-text" title={localeName} onPress={() => setPicker('locale')} />

              <AppText variant="label" style={[styles.groupLabel, styles.gap]}>{t('onb.country')}</AppText>
              <AppText variant="caption" color={colors.muted} style={styles.groupHint}>{t('country.subtitle')}</AppText>
              <Row testID="onb-country-open" icon={value.country_code ? undefined : 'magnify'}
                leading={value.country_code ? flagEmoji(value.country_code) : undefined}
                title={value.country_code ? countryName(value.country_code, loc) : t('country.search')}
                onPress={() => setPicker('country')} />
              {!value.country_code && suggestedCountry ? (
                <Row testID="onb-country-suggested" leading={flagEmoji(suggestedCountry)}
                  title={t('onb.countrySuggested', { country: countryName(suggestedCountry, loc) })}
                  onPress={() => onChange({ country_code: suggestedCountry })} />
              ) : null}
            </>
          ) : null}
        </View>
      ) : null}

      {stage === 'goals' ? (
        <View testID="onb-goals">
          <Title title={t('onb.goals.title')} subtitle={t('onb.goals.subtitle')} />
          {ONBOARDING_GOAL_ORDER.map((g) => {
            const on = value.learning_goals.includes(g);
            return (
              <Option key={g} testID={`onb-goal-${g}`} title={t(`goal.${g}` as MessageKey)} selected={on} multi
                onPress={() => onChange({ learning_goals: on ? value.learning_goals.filter((x) => x !== g) : [...value.learning_goals, g] })} />
            );
          })}
        </View>
      ) : null}

      {stage === 'routine' ? (
        <View testID="onb-daily">
          <Title title={t('onb.routine.title')} subtitle={t('daily.subtitle')} />
          {DAILY_MINUTES.map((m) => (
            <Option key={m} testID={`onb-daily-${m}`} title={t('daily.minutes', { count: m })}
              subtitle={t('onb.routine.words', { count: estimatedWordsPerDay(m) })}
              badge={m === RECOMMENDED_MINUTES ? t('daily.recommended') : undefined}
              selected={value.daily_minutes === m} onPress={() => onChange({ daily_minutes: m })} />
          ))}
          <AppText variant="caption" color={colors.muted} style={styles.hint}>{t('onb.routine.note')}</AppText>
        </View>
      ) : null}

      <SearchPicker testID="country-picker" visible={picker === 'country'} title={t('country.title')}
        placeholder={t('country.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={countrySections} selectedKey={value.country_code}
        onSelect={(code) => { onChange({ country_code: code }); setPicker(null); }} onClose={() => setPicker(null)} />
      <SearchPicker testID="explanation-picker" visible={picker === 'explanation'} title={t('language.explanation')}
        placeholder={t('common.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={explanationSections} selectedKey={value.explanation_language}
        onSelect={(code) => { onChange({ explanation_language: code }); setPicker(null); }} onClose={() => setPicker(null)} />
      <SearchPicker testID="locale-picker" visible={picker === 'locale'} title={t('language.interface')}
        placeholder={t('common.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={localeSections} selectedKey={loc}
        onSelect={(code) => { onChange({ interface_locale: code as InterfaceLocale }); setPicker(null); }} onClose={() => setPicker(null)} />
    </View>
  );
}

function Title({ title, subtitle }: { title: string; subtitle?: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ marginBottom: 18 }}>
      <AppText variant="display" accessibilityRole="header">{title}</AppText>
      {subtitle ? <AppText variant="body" color={colors.muted} style={{ marginTop: 6 }}>{subtitle}</AppText> : null}
    </View>
  );
}

function Option({ title, subtitle, selected, onPress, testID, code, badge, multi }: {
  title: string; subtitle?: string; selected?: boolean; onPress: () => void; testID: string;
  code?: string; badge?: string; multi?: boolean;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable onPress={onPress} testID={testID}
      accessibilityRole={multi ? 'checkbox' : 'radio'}
      accessibilityState={multi ? { checked: !!selected } : { selected: !!selected }}
      accessibilityLabel={[code && code !== '?' ? code : null, title, subtitle].filter(Boolean).join(', ')}
      style={({ pressed }) => [styles.option, selected && styles.optionOn, pressed && { opacity: 0.85 }]}>
      {code ? (
        <View style={[styles.code, selected && styles.codeOn]}>
          <AppText variant="label" color={selected ? colors.onBrand : colors.onBrandTertiary}>{code}</AppText>
        </View>
      ) : null}
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{title}</AppText>
        {subtitle ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{subtitle}</AppText> : null}
      </View>
      {badge ? <View style={styles.badge}><AppText variant="caption" color={colors.onBrandTertiary}>{badge}</AppText></View> : null}
      {selected ? <Icon name={multi ? 'checkbox-marked' : 'check-circle'} size={22} color={colors.brand} />
        : multi ? <Icon name="checkbox-blank-outline" size={22} color={colors.borderStrong} /> : null}
    </Pressable>
  );
}

function Row({ title, onPress, testID, icon, leading }: {
  title: string; onPress: () => void; testID: string; icon?: React.ComponentProps<typeof Icon>['name']; leading?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable onPress={onPress} testID={testID} accessibilityRole="button" accessibilityLabel={title}
      style={({ pressed }) => [styles.option, pressed && { opacity: 0.85 }]}>
      {leading ? <AppText size={22}>{leading}</AppText> : icon ? <Icon name={icon} size={22} color={colors.muted} /> : null}
      <AppText variant="bodyStrong" style={{ flex: 1 }}>{title}</AppText>
      <Icon name="chevron-right" size={22} color={colors.muted} />
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  groupLabel: { marginBottom: 2 },
  groupHint: { marginBottom: t.spacing.sm },
  gap: { marginTop: t.spacing.xl },
  hint: { marginTop: t.spacing.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  option: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, minHeight: t.layout.minTouch + 8,
    paddingHorizontal: t.spacing.lg, paddingVertical: t.spacing.md, marginBottom: t.spacing.sm,
    borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  optionOn: { borderColor: t.colors.brand, backgroundColor: t.colors.brandTertiary },
  code: { minWidth: 36, height: 28, borderRadius: t.radius.sm, alignItems: 'center', justifyContent: 'center', backgroundColor: t.colors.brandTertiary },
  codeOn: { backgroundColor: t.colors.brand },
  badge: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: t.radius.sm, backgroundColor: t.colors.brandTertiary },
}));
