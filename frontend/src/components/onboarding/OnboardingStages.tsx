/**
 * The three onboarding stages, shared by both entry points so there is one set of questions:
 *   app/(auth)/get-started.tsx  before sign-up (choices kept on the device as a draft)
 *   app/onboarding.tsx          after sign-up when no draft exists (e.g. a new Google account)
 * Stage 1 "Your English": compact 2-column level grid, English variety, grouped language & region card.
 * Stage 2 "Your goals": balanced 2-column goal grid with icons, optional.
 * Stage 3 "Your routine": 2x2 pace selector + live personalised plan summary card.
 * Every question has a default or is optional, so each stage can be passed in one tap.
 */
import React, { useCallback, useMemo, useState } from 'react';
import { View, Pressable } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';
import { cefrTones, makeStyles, stageTones, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { SearchPicker, type PickerSection } from '@/src/components/SearchPicker';
import { selectHaptic } from '@/src/utils/feedback';
import { appTranslationStatus, EXPLANATION_LANGUAGES, INTERFACE_LOCALES, translate, type InterfaceLocale } from '@/src/i18n/core';
import { DICTIONARIES } from '@/src/i18n/messages';
import type { MessageKey } from '@/src/i18n/messages/en';
import { countryName, flagEmoji, popularCountries, searchCountries, sortedCountries } from '@/src/i18n/countries';
import { zoneLabel } from '@/src/i18n/timezones';
import {
  DAILY_MINUTES, ENGLISH_VARIANTS, estimatedWordsPerDay, ONBOARDING_GOAL_ORDER, RECOMMENDED_MINUTES,
  type EnglishVariant, type LearningGoal, type OnboardingLevel, type OnboardingStage,
} from '@/src/i18n/preferences';
import { CEFR_LEVELS, LEVEL_DESCRIPTIONS, LEVEL_NAMES } from '@/src/utils/cefr';
import { PLACEMENT_DISCLAIMER, PLACEMENT_QUESTIONS, scorePlacement } from '@/src/utils/placementCheck';

const SAMPLE_WORD: Record<string, { word: string; nuance: string }> = {
  A1: { word: 'everyday', nuance: 'ordinary and used in daily life' },
  A2: { word: 'curious', nuance: 'eager to learn or understand' },
  B1: { word: 'adaptable', nuance: 'able to adjust when plans change' },
  B2: { word: 'resilient', nuance: 'quick to bounce back from setbacks' },
  C1: { word: 'eloquent', nuance: 'clear, vivid and persuasive in expression' },
  C2: { word: 'nuanced', nuance: 'showing subtle shades of meaning' },
};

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
type IconName = React.ComponentProps<typeof Icon>['name'];

const GOAL_ICONS: Record<LearningGoal, IconName> = {
  everyday: 'chat-outline',
  academic: 'school-outline',
  proficiency_test: 'certificate-outline',
  professional: 'briefcase-outline',
  speaking: 'account-voice',
  reading: 'book-open-page-variant-outline',
  writing: 'fountain-pen-tip',
  study_abroad: 'airplane-takeoff',
  career: 'trending-up',
};

const PACE_DOTS: Record<number, number> = {
  5: 1,
  10: 2,
  15: 3,
  20: 4,
};

export function OnboardingStages({
  stage, value, onChange, t, suggestedCountry, suggestionSource, timeZone, showLanguageAndCountry = true,
}: {
  stage: OnboardingStage;
  value: OnboardingChoices;
  onChange: (patch: Partial<OnboardingChoices>) => void;
  t: T;
  /** Country suggested from the device time zone or locale; one tap to accept, never applied silently. */
  suggestedCountry?: string | null;
  /** Why this country was suggested, so learners understand the prompt. */
  suggestionSource?: 'timezone' | 'locale' | null;
  /** Detected IANA time zone shown read-only during onboarding (editable later in Preferences). */
  timeZone?: string | null;
  /** The app language and country are already set for signed-in learners who came through sign-up. */
  showLanguageAndCountry?: boolean;
}) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const stagePalette = stageTones[scheme];
  const reducedMotion = useReducedMotion();
  const [picker, setPicker] = useState<'country' | 'explanation' | 'locale' | null>(null);
  const [checkOpen, setCheckOpen] = useState(false);
  const [checkAnswers, setCheckAnswers] = useState<Record<string, number>>({});
  const loc = value.interface_locale;
  const enterAnim = reducedMotion ? undefined : FadeInDown.duration(220);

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
    return [{
      title: '',
      data: EXPLANATION_LANGUAGES
        .filter((l) => !ql || l.englishName.toLowerCase().includes(ql) || l.nativeName.toLowerCase().includes(ql) || l.code === ql)
        .map((l) => ({ key: l.code, label: l.nativeName, sublabel: l.englishName })),
    }];
  }, []);

  const localeSections = useCallback((): PickerSection[] => [{
    title: '',
    data: INTERFACE_LOCALES.map((l) => ({
      key: l.code,
      label: l.nativeName,
      sublabel: l.code === 'en' ? l.englishName : appTranslationStatus(l.code) === 'partial'
        ? `${l.englishName} · ${translate(DICTIONARIES, l.code, 'language.partial')}` : l.englishName,
    })),
  }], []);

  const explanationName = EXPLANATION_LANGUAGES.find((l) => l.code === value.explanation_language)?.nativeName ?? 'English';
  const localeName = useMemo(() => {
    const l = INTERFACE_LOCALES.find((x) => x.code === loc);
    if (!l) return 'English';
    return appTranslationStatus(l.code) === 'partial' ? `${l.nativeName} · ${t('language.partial')}` : l.nativeName;
  }, [loc, t]);

  const levelSummary = value.level
    ? `${value.level} · ${LEVEL_NAMES[value.level]}`
    : `B1 · ${t('onb.notSure')}`;
  const previewLevel = value.level ?? 'B1';
  const sample = SAMPLE_WORD[previewLevel] ?? SAMPLE_WORD.B1;
  const update = (patch: Partial<OnboardingChoices>) => {
    selectHaptic();
    onChange(patch);
  };

  return (
    <View>
      {stage === 'english' ? (
        <Animated.View key="english" entering={enterAnim} testID="onb-english">
          <Title
            eyebrow="Personalise"
            title={t('onb.english.title')}
            subtitle={t('onb.english.subtitle')}
          />

          <SectionMeta label={t('onb.level')} hint={t('onb.levelHint')} />
          <View style={[styles.sampleStrip, { backgroundColor: stagePalette.wordBg }]} testID="onb-level-sample">
            <View style={{ flex: 1 }}>
              <AppText variant="overline" color={colors.brand}>
                {`EXAMPLE ${previewLevel} WORD`}
              </AppText>
              <AppText variant="heading" color={stagePalette.wordInk} style={{ marginTop: 2 }}>
                {sample.word}
              </AppText>
              <AppText variant="caption" color={stagePalette.wordMuted}>
                {sample.nuance}
              </AppText>
            </View>
            <Icon name="star-four-points" size={20} color={colors.accent} />
          </View>
          <View style={styles.levelGrid}>
            {CEFR_LEVELS.map((lv) => (
              <LevelTile
                key={lv}
                testID={`onb-level-${lv}`}
                code={lv}
                title={LEVEL_NAMES[lv]}
                subtitle={LEVEL_DESCRIPTIONS[lv]}
                selected={value.level === lv}
                onPress={() => update({ level: lv })}
              />
            ))}
          </View>
          <Option
            testID="onb-level-notsure"
            code="?"
            title={t('onb.notSure')}
            subtitle="Starts at B1 and adjusts as you practise"
            selected={value.level == null}
            onPress={() => update({ level: null })}
          />

          <View style={styles.checkCard} testID="onb-quick-check">
            <Pressable
              testID="onb-quick-check-toggle"
              onPress={() => setCheckOpen((o) => !o)}
              accessibilityRole="button"
              accessibilityState={{ expanded: checkOpen }}
              style={({ pressed }) => [styles.checkHeader, pressed && { opacity: 0.8 }]}
            >
              <Icon name="clipboard-text-outline" size={18} color={colors.brand} />
              <View style={{ flex: 1 }}>
                <AppText variant="label" color={colors.brand}>Optional 1-minute check</AppText>
                <AppText variant="caption" color={colors.muted}>5 quick questions to suggest a starting level</AppText>
              </View>
              <Icon name={checkOpen ? 'chevron-up' : 'chevron-down'} size={20} color={colors.muted} />
            </Pressable>
            {checkOpen ? (
              <View style={styles.checkBody}>
                <AppText variant="caption" color={colors.muted} style={{ lineHeight: 18 }}>
                  {PLACEMENT_DISCLAIMER}
                </AppText>
                {PLACEMENT_QUESTIONS.map((pq, qi) => (
                  <View key={pq.id} style={styles.checkQ}>
                    <AppText variant="label" color={colors.onSurface}>{`${qi + 1}. ${pq.prompt}`}</AppText>
                    <View style={styles.chips}>
                      {pq.options.map((opt, oi) => (
                        <Chip
                          key={opt}
                          label={opt}
                          selected={checkAnswers[pq.id] === oi}
                          onPress={() => {
                            selectHaptic();
                            setCheckAnswers((prev) => ({ ...prev, [pq.id]: oi }));
                          }}
                          testID={`onb-check-${pq.id}-${oi}`}
                        />
                      ))}
                    </View>
                  </View>
                ))}
                {Object.keys(checkAnswers).length === PLACEMENT_QUESTIONS.length ? (() => {
                  const res = scorePlacement(checkAnswers);
                  return (
                    <View style={styles.checkResult} testID="onb-quick-check-result">
                      <AppText variant="bodyStrong" color={colors.onSurface}>
                        {`${res.correct}/${res.total} — Suggested starting level: ${res.suggestedLevel} (${LEVEL_NAMES[res.suggestedLevel]})`}
                      </AppText>
                      <View style={{ flexDirection: 'row', gap: 10, flexWrap: 'wrap' }}>
                        <Pressable
                          testID="onb-quick-check-apply"
                          onPress={() => {
                            update({ level: res.suggestedLevel });
                            setCheckOpen(false);
                          }}
                          accessibilityRole="button"
                          style={styles.checkApplyBtn}
                        >
                          <AppText variant="label" color={colors.onBrand}>{`Use ${res.suggestedLevel}`}</AppText>
                        </Pressable>
                        <Pressable
                          testID="onb-quick-check-reset"
                          onPress={() => setCheckAnswers({})}
                          accessibilityRole="button"
                          style={styles.checkResetBtn}
                        >
                          <AppText variant="label" color={colors.brand}>Retake</AppText>
                        </Pressable>
                      </View>
                    </View>
                  );
                })() : (
                  <AppText variant="caption" color={colors.muted}>
                    {`${Object.keys(checkAnswers).length} of ${PLACEMENT_QUESTIONS.length} answered`}
                  </AppText>
                )}
              </View>
            ) : null}
          </View>

          <View style={styles.blockGap}>
            <SectionMeta label={t('onb.variety')} />
            <View style={styles.chips}>
              {ENGLISH_VARIANTS.map((v) => (
                <Chip
                  key={v}
                  label={t(`english.${v}` as MessageKey)}
                  selected={value.english_variant === v}
                  onPress={() => update({ english_variant: v as EnglishVariant })}
                  testID={`onb-english-${v}`}
                />
              ))}
            </View>
            <View style={styles.infoNote}>
              <Icon name="information-outline" size={16} color={colors.accent} />
              <AppText variant="caption" color={colors.onSurfaceTertiary} style={styles.infoNoteText}>
                {t(`english.${value.english_variant}Desc` as MessageKey)}
              </AppText>
            </View>
          </View>

          <View style={styles.blockGap}>
            <SectionMeta label={showLanguageAndCountry ? 'Language & region' : t('language.explanation')} />
            <View style={styles.groupCard}>
              <GroupedRow
                testID="onb-explanation-open"
                icon="translate"
                label={t('language.explanation')}
                hint={t('language.explanationHint')}
                value={explanationName}
                onPress={() => setPicker('explanation')}
              />

              {showLanguageAndCountry ? (
                <>
                  <View style={styles.rowDivider} />
                  <GroupedRow
                    testID="onb-locale-open"
                    icon="cellphone-text"
                    label={t('language.interface')}
                    hint={t('language.interfaceHint')}
                    value={localeName}
                    onPress={() => setPicker('locale')}
                  />

                  <View style={styles.rowDivider} />
                  <GroupedRow
                    testID="onb-country-open"
                    icon={value.country_code ? undefined : 'earth'}
                    leading={value.country_code ? flagEmoji(value.country_code) : undefined}
                    label={t('onb.country')}
                    hint={t('country.subtitle')}
                    value={value.country_code ? countryName(value.country_code, loc) : t('common.notSet')}
                    onPress={() => setPicker('country')}
                  />

                  {!value.country_code && suggestedCountry ? (
                    <Pressable
                      testID="onb-country-suggested"
                      onPress={() => onChange({ country_code: suggestedCountry })}
                      accessibilityRole="button"
                      accessibilityLabel={t('onb.countrySuggested', { country: countryName(suggestedCountry, loc) })}
                      style={({ pressed }) => [styles.suggestBar, pressed && { opacity: 0.78 }]}
                    >
                      <AppText size={16}>{flagEmoji(suggestedCountry)}</AppText>
                      <View style={{ flex: 1 }}>
                        <AppText variant="label" color={colors.brand}>
                          {t('onb.countrySuggested', { country: countryName(suggestedCountry, loc) })}
                        </AppText>
                        <AppText variant="caption" color={colors.muted}>
                          {suggestionSource === 'timezone'
                            ? 'Suggested from your device time zone'
                            : 'Suggested from your device region'}
                        </AppText>
                      </View>
                      <AppText variant="caption" color={colors.accent}>Optional</AppText>
                    </Pressable>
                  ) : null}

                  {timeZone ? (
                    <>
                      <View style={styles.rowDivider} />
                      <View style={styles.groupedRow} testID="onb-timezone-row">
                        <View style={styles.groupedIcon}>
                          <Icon name="clock-outline" size={18} color={colors.brand} />
                        </View>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">Time zone</AppText>
                          <AppText variant="caption" color={colors.muted} style={{ marginTop: 1 }}>
                            Sets when each learning day resets. Editable in Preferences.
                          </AppText>
                          <AppText variant="label" color={colors.brand} style={{ marginTop: 4 }}>
                            {zoneLabel(timeZone)}
                          </AppText>
                        </View>
                      </View>
                    </>
                  ) : null}
                </>
              ) : null}
            </View>
          </View>
        </Animated.View>
      ) : null}

      {stage === 'goals' ? (
        <Animated.View key="goals" entering={enterAnim} testID="onb-goals">
          <Title
            eyebrow={value.learning_goals.length > 0 ? `${value.learning_goals.length} selected` : 'Optional'}
            title={t('onb.goals.title')}
            subtitle={t('onb.goals.subtitle')}
          />

          <View style={styles.goalGrid}>
            {ONBOARDING_GOAL_ORDER.map((g, idx) => {
              const on = value.learning_goals.includes(g);
              const isOddLast = idx === ONBOARDING_GOAL_ORDER.length - 1 && ONBOARDING_GOAL_ORDER.length % 2 === 1;
              return (
                <GoalTile
                  key={g}
                  testID={`onb-goal-${g}`}
                  icon={GOAL_ICONS[g]}
                  title={t(`goal.${g}` as MessageKey)}
                  selected={on}
                  fullWidth={isOddLast}
                  onPress={() => update({
                    learning_goals: on
                      ? value.learning_goals.filter((x) => x !== g)
                      : [...value.learning_goals, g],
                  })}
                />
              );
            })}
          </View>

          <View style={styles.whyBox}>
            <Icon name="compass-outline" size={16} color={colors.accent} />
            <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>
              {value.learning_goals.includes('reading')
                ? 'Your goals tailor reading suggestions, real-world scenarios, learning paths and new-word priority. For reading, articles across all topics are recommended by level. Due reviews always come first.'
                : 'Your goals tailor reading suggestions, real-world scenarios, learning paths and new-word priority. Due reviews always come first.'}
            </AppText>
          </View>
        </Animated.View>
      ) : null}

      {stage === 'routine' ? (
        <Animated.View key="routine" entering={enterAnim} testID="onb-daily">
          <Title
            eyebrow="Final step"
            title={t('onb.routine.title')}
            subtitle={t('daily.subtitle')}
          />

          <View style={styles.paceGrid}>
            {DAILY_MINUTES.map((m) => (
              <PaceTile
                key={m}
                testID={`onb-daily-${m}`}
                minutes={m}
                title={t('daily.minutes', { count: m })}
                subtitle={t('onb.routine.words', { count: estimatedWordsPerDay(m) })}
                badge={m === RECOMMENDED_MINUTES ? t('daily.recommended') : undefined}
                selected={value.daily_minutes === m}
                onPress={() => update({ daily_minutes: m })}
              />
            ))}
          </View>

          <View style={styles.summaryCard} testID="onb-plan-summary">
            <View style={styles.summaryHeader}>
              <Icon name="bookmark-check-outline" size={18} color={colors.accent} />
              <AppText variant="overline" color={colors.accent} style={styles.summaryEyebrow}>
                Your starting plan
              </AppText>
            </View>
            <View style={styles.summaryRows}>
              <SummaryRow label={t('onb.level')} value={levelSummary} />
              <View style={styles.summaryDivider} />
              <SummaryRow label={t('onb.variety')} value={t(`english.${value.english_variant}` as MessageKey)} />
              <View style={styles.summaryDivider} />
              <SummaryRow label={t('language.explanation')} value={explanationName} />
              <View style={styles.summaryDivider} />
              <SummaryRow
                label={t('summary.goal')}
                value={value.learning_goals.length
                  ? value.learning_goals.map((g) => t(`goal.${g}` as MessageKey)).join(', ')
                  : 'General vocabulary'}
              />
              <View style={styles.summaryDivider} />
              <SummaryRow
                label={t('summary.daily')}
                value={`${t('daily.minutes', { count: value.daily_minutes })} · ~${estimatedWordsPerDay(value.daily_minutes)} words/day (reviews + new)`}
              />
            </View>
          </View>

          <View style={styles.whyBox}>
            <Icon name="history" size={16} color={colors.muted} />
            <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>
              {t('onb.routine.note')}
            </AppText>
          </View>
        </Animated.View>
      ) : null}

      <SearchPicker
        testID="country-picker"
        visible={picker === 'country'}
        title={t('country.title')}
        placeholder={t('country.search')}
        emptyText={t('common.noMatches')}
        closeLabel={t('common.cancel')}
        sectionsFor={countrySections}
        selectedKey={value.country_code}
        onSelect={(code) => { onChange({ country_code: code }); setPicker(null); }}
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
        selectedKey={value.explanation_language}
        onSelect={(code) => { onChange({ explanation_language: code }); setPicker(null); }}
        onClose={() => setPicker(null)}
      />
      <SearchPicker
        testID="locale-picker"
        visible={picker === 'locale'}
        title={t('language.interface')}
        placeholder={t('common.search')}
        emptyText={t('common.noMatches')}
        closeLabel={t('common.cancel')}
        sectionsFor={localeSections}
        selectedKey={loc}
        onSelect={(code) => { onChange({ interface_locale: code as InterfaceLocale }); setPicker(null); }}
        onClose={() => setPicker(null)}
      />
    </View>
  );
}

function Title({ eyebrow, title, subtitle }: { eyebrow?: string; title: string; subtitle?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.titleWrap}>
      {eyebrow ? (
        <View style={styles.eyebrowPill}>
          <View style={styles.eyebrowDot} />
          <AppText variant="overline" color={colors.onBrandTertiary} style={styles.eyebrowText}>
            {eyebrow}
          </AppText>
        </View>
      ) : null}
      <AppText variant="display" accessibilityRole="header">{title}</AppText>
      {subtitle ? (
        <AppText variant="body" color={colors.muted} style={{ marginTop: 6 }}>{subtitle}</AppText>
      ) : null}
    </View>
  );
}

function SectionMeta({ label, hint }: { label: string; hint?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.sectionMeta}>
      <AppText variant="label" color={colors.onSurface}>{label}</AppText>
      {hint ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{hint}</AppText> : null}
    </View>
  );
}

function LevelTile({ code, title, subtitle, selected, onPress, testID }: {
  code: string; title: string; subtitle: string; selected?: boolean; onPress: () => void; testID: string;
}) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  const band = code.toUpperCase()[0];
  const tone = band === 'A' ? cefrTones[scheme].A : band === 'C' ? cefrTones[scheme].C : cefrTones[scheme].B;
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="radio"
      accessibilityState={{ selected: !!selected }}
      accessibilityLabel={[code, title, subtitle].join(', ')}
      style={({ pressed }) => [styles.levelTile, selected && styles.tileOn, pressed && styles.tilePressed]}
    >
      <View style={styles.levelTop}>
        <View style={[styles.code, { backgroundColor: selected ? colors.brand : tone.bg }]}>
          <AppText variant="label" color={selected ? colors.onBrand : tone.ink}>{code}</AppText>
        </View>
        {selected ? (
          <Icon name="check-circle" size={20} color={colors.brand} />
        ) : (
          <View style={styles.radioIdle} />
        )}
      </View>
      <AppText variant="bodyStrong" style={{ marginTop: 8 }}>{title}</AppText>
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 3, fontSize: 12, lineHeight: 16 }}>
        {subtitle}
      </AppText>
    </Pressable>
  );
}

function Option({ title, subtitle, selected, onPress, testID, code }: {
  title: string; subtitle?: string; selected?: boolean; onPress: () => void; testID: string; code?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="radio"
      accessibilityState={{ selected: !!selected }}
      accessibilityLabel={[code && code !== '?' ? code : null, title, subtitle].filter(Boolean).join(', ')}
      style={({ pressed }) => [styles.option, selected && styles.tileOn, pressed && styles.tilePressed]}
    >
      {code ? (
        <View style={[styles.code, selected && styles.codeOn]}>
          <AppText variant="label" color={selected ? colors.onBrand : colors.onBrandTertiary}>{code}</AppText>
        </View>
      ) : null}
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{title}</AppText>
        {subtitle ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{subtitle}</AppText> : null}
      </View>
      {selected ? <Icon name="check-circle" size={22} color={colors.brand} /> : <View style={styles.radioIdle} />}
    </Pressable>
  );
}

function GoalTile({ icon, title, selected, fullWidth, onPress, testID }: {
  icon: IconName; title: string; selected?: boolean; fullWidth?: boolean; onPress: () => void; testID: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: !!selected }}
      accessibilityLabel={title}
      style={({ pressed }) => [
        styles.goalTile,
        fullWidth && styles.goalTileFull,
        selected && styles.tileOn,
        pressed && styles.tilePressed,
      ]}
    >
      <View style={fullWidth ? styles.goalFullRow : styles.goalTop}>
        <View style={[styles.goalIconBox, selected && styles.goalIconBoxOn]}>
          <Icon name={icon} size={18} color={selected ? colors.onBrand : colors.brand} />
        </View>
        {fullWidth ? <AppText variant="bodyStrong" style={{ flex: 1 }}>{title}</AppText> : null}
        <Icon
          name={selected ? 'checkbox-marked' : 'checkbox-blank-outline'}
          size={20}
          color={selected ? colors.brand : colors.borderStrong}
        />
      </View>
      {!fullWidth ? (
        <AppText variant="label" color={colors.onSurface} style={{ marginTop: 7, lineHeight: 18 }}>
          {title}
        </AppText>
      ) : null}
    </Pressable>
  );
}

function PaceTile({ minutes, title, subtitle, badge, selected, onPress, testID }: {
  minutes: number; title: string; subtitle: string; badge?: string; selected?: boolean; onPress: () => void; testID: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const dots = PACE_DOTS[minutes] ?? 2;
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="radio"
      accessibilityState={{ selected: !!selected }}
      accessibilityLabel={[title, subtitle, badge].filter(Boolean).join(', ')}
      style={({ pressed }) => [styles.paceTile, selected && styles.tileOn, pressed && styles.tilePressed]}
    >
      <View style={styles.paceTop}>
        <View style={styles.paceDots}>
          {[1, 2, 3, 4].map((i) => (
            <View
              key={i}
              style={[
                styles.paceDot,
                i <= dots && (selected ? styles.paceDotActive : styles.paceDotWarm),
              ]}
            />
          ))}
        </View>
        {selected ? <Icon name="check-circle" size={20} color={colors.brand} /> : <View style={styles.radioIdle} />}
      </View>
      <AppText variant="heading" style={{ marginTop: 10 }}>{title}</AppText>
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{subtitle}</AppText>
      {badge ? (
        <View style={styles.badge}>
          <AppText variant="overline" color={colors.onWarningSoft} style={{ fontSize: 11 }}>{badge}</AppText>
        </View>
      ) : null}
    </Pressable>
  );
}

function GroupedRow({ label, hint, value, onPress, testID, icon, leading }: {
  label: string; hint?: string; value: string; onPress: () => void; testID: string;
  icon?: IconName; leading?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={`${label}: ${value}`}
      style={({ pressed }) => [styles.groupedRow, pressed && { backgroundColor: colors.surfaceTertiary }]}
    >
      <View style={styles.groupedIcon}>
        {leading ? (
          <AppText size={18}>{leading}</AppText>
        ) : icon ? (
          <Icon name={icon} size={18} color={colors.brand} />
        ) : null}
      </View>
      <View style={{ flex: 1 }}>
        <AppText variant="bodyStrong">{label}</AppText>
        {hint ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 1 }}>{hint}</AppText> : null}
        <AppText variant="label" color={colors.brand} style={{ marginTop: 4 }}>{value}</AppText>
      </View>
      <Icon name="chevron-right" size={20} color={colors.muted} />
    </Pressable>
  );
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.summaryRow}>
      <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{label}</AppText>
      <AppText variant="label" color={colors.onSurface} style={{ textAlign: 'right', flexShrink: 1 }}>{value}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  titleWrap: { marginBottom: t.spacing.lg },
  eyebrowPill: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brandTertiary,
    marginBottom: 10,
  },
  eyebrowDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: t.colors.brand },
  eyebrowText: { textTransform: 'uppercase', letterSpacing: 0.6, fontSize: 11 },
  sectionMeta: { marginBottom: t.spacing.sm },
  blockGap: { marginTop: t.spacing.xl },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  infoNote: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.sm,
    paddingHorizontal: t.spacing.md,
    paddingVertical: 10,
    borderRadius: t.radius.md,
    backgroundColor: t.colors.surfaceTertiary,
  },
  infoNoteText: { flex: 1, lineHeight: 18 },
  sampleStrip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md,
    borderRadius: t.radius.md,
    marginBottom: t.spacing.md,
  },
  levelGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
    marginBottom: t.spacing.sm,
  },
  levelTile: {
    width: '48.4%',
    flexGrow: 1,
    minHeight: t.layout.minTouch + 64,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderColor: 'transparent',
    backgroundColor: t.colors.surfaceTertiary,
  },
  levelTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  tileOn: {
    borderColor: t.colors.brand,
    borderWidth: 2,
    borderBottomWidth: 3.5,
    backgroundColor: t.colors.brandTertiary,
  },
  tilePressed: { opacity: 0.9, transform: [{ scale: 0.985 }] },
  radioIdle: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 1.5,
    borderColor: t.colors.borderStrong,
  },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    minHeight: t.layout.minTouch + 8,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderColor: 'transparent',
    backgroundColor: t.colors.surfaceTertiary,
  },
  code: {
    minWidth: 36,
    height: 26,
    borderRadius: t.radius.sm,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: t.colors.brandTertiary,
  },
  codeOn: { backgroundColor: t.colors.brand },
  groupCard: {
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.surfaceTertiary,
    overflow: 'hidden',
  },
  groupedRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    minHeight: t.layout.minTouch + 16,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md,
  },
  groupedIcon: {
    width: 36,
    height: 36,
    borderRadius: t.radius.sm,
    backgroundColor: t.colors.brandTertiary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  rowDivider: { height: 1, backgroundColor: t.colors.divider, marginLeft: 68 },
  suggestBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    minHeight: t.layout.minTouch,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: 10,
    backgroundColor: t.colors.warningSoft,
    borderTopWidth: 1,
    borderTopColor: t.colors.border,
  },
  goalGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
  },
  goalTile: {
    width: '48.4%',
    flexGrow: 1,
    minHeight: t.layout.minTouch + 32,
    paddingHorizontal: t.spacing.md,
    paddingVertical: 10,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderColor: 'transparent',
    backgroundColor: t.colors.surfaceTertiary,
  },
  goalTileFull: {
    width: '100%',
    minHeight: t.layout.minTouch + 6,
  },
  goalTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  goalFullRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  goalIconBox: {
    width: 32,
    height: 32,
    borderRadius: t.radius.sm,
    backgroundColor: t.colors.brandTertiary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  goalIconBoxOn: { backgroundColor: t.colors.brand },
  whyBox: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
    paddingHorizontal: 4,
  },
  paceGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
  },
  paceTile: {
    width: '48.4%',
    flexGrow: 1,
    minHeight: t.layout.minTouch + 74,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderColor: 'transparent',
    backgroundColor: t.colors.surfaceTertiary,
  },
  paceTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  paceDots: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  paceDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: t.colors.track },
  paceDotWarm: { backgroundColor: t.colors.accent },
  paceDotActive: { backgroundColor: t.colors.brand },
  badge: {
    alignSelf: 'flex-start',
    marginTop: t.spacing.sm,
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.warningSoft,
  },
  summaryCard: {
    marginTop: t.spacing.xl,
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.brandTertiary,
    padding: t.spacing.lg,
  },
  summaryHeader: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: t.spacing.md },
  summaryEyebrow: { textTransform: 'uppercase', letterSpacing: 0.6 },
  summaryRows: { gap: 10 },
  summaryRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  summaryDivider: { height: 1, backgroundColor: t.colors.divider },
  checkCard: {
    marginTop: t.spacing.sm,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary,
    overflow: 'hidden',
  },
  checkHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md,
    minHeight: t.layout.minTouch + 8,
  },
  checkBody: {
    gap: t.spacing.md,
    paddingHorizontal: t.spacing.lg,
    paddingBottom: t.spacing.lg,
    borderTopWidth: 1,
    borderTopColor: t.colors.divider,
    paddingTop: t.spacing.md,
  },
  checkQ: { gap: t.spacing.xs },
  checkResult: {
    gap: t.spacing.sm,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    backgroundColor: t.colors.brandTertiary,
  },
  checkApplyBtn: {
    minHeight: 40,
    paddingHorizontal: t.spacing.lg,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brand,
    alignItems: 'center',
    justifyContent: 'center',
  },
  checkResetBtn: {
    minHeight: 40,
    paddingHorizontal: t.spacing.lg,
    borderRadius: t.radius.pill,
    borderWidth: 1.5,
    borderColor: t.colors.brand,
    alignItems: 'center',
    justifyContent: 'center',
  },
}));
