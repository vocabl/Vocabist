/**
 * User preferences on the device (mirrors backend/preferences.py). Pure; no RN imports.
 * Country, interface language, explanation language and English variant are independent.
 */
import type { DateFormat, InterfaceLocale, TimeFormat, WeekStart } from './core';

export type EnglishVariant = 'international' | 'american' | 'british' | 'australian' | 'canadian';
export type LearningGoal = 'everyday' | 'speaking' | 'professional' | 'study_abroad' | 'academic'
  | 'reading' | 'writing' | 'proficiency_test' | 'career';
export type Appearance = 'system' | 'light' | 'dark';
export type Difficulty = 'gentle' | 'balanced' | 'challenging';

export type NotificationPrefs = {
  daily_reminder: boolean;
  review_reminder: boolean;
  streak_reminder: boolean;
  reminder_time: string; // "HH:MM", 24-hour
  permission: 'unknown' | 'granted' | 'denied';
};

export type Preferences = {
  country_code: string | null;
  interface_locale: InterfaceLocale;
  learning_language: 'en';
  explanation_language: string;
  english_variant: EnglishVariant;
  timezone: string | null;
  timezone_mode: 'device' | 'manual';
  timezone_updated_at: string | null;
  time_format: TimeFormat;
  date_format: DateFormat;
  week_start: WeekStart;
  appearance: Appearance;
  difficulty: Difficulty;
  learning_goals: LearningGoal[];
  notifications: NotificationPrefs;
  regional_confirmed: boolean;
  onboarding_version: number | null;
};

export const ENGLISH_VARIANTS: EnglishVariant[] = ['international', 'american', 'british', 'australian', 'canadian'];
export const LEARNING_GOALS: LearningGoal[] = ['everyday', 'speaking', 'professional', 'study_abroad', 'academic',
  'reading', 'writing', 'proficiency_test', 'career'];
export const DAILY_MINUTES = [5, 10, 15, 20] as const;
/** Values the server still accepts for existing profiles but no longer offers (backend/preferences.py). */
export const LEGACY_DAILY_MINUTES = [30] as const;

/** The daily-goal choices to show: the offered ones, plus the learner's current value if it is a
 *  legacy one, so the screen always shows what is really set. */
export function dailyMinuteOptions(current?: number | null): number[] {
  const opts: number[] = [...DAILY_MINUTES];
  if (current != null && (LEGACY_DAILY_MINUTES as readonly number[]).includes(current)) opts.push(current);
  return opts;
}
export const RECOMMENDED_MINUTES = 10;

/** CEFR levels onboarding can store (same list as src/utils/cefr.ts; a test keeps them equal). */
export const ONBOARDING_LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'] as const;
export type OnboardingLevel = (typeof ONBOARDING_LEVELS)[number];
const isLevel = (x: unknown): x is OnboardingLevel =>
  typeof x === 'string' && (ONBOARDING_LEVELS as readonly string[]).includes(x);

/**
 * About how many words a daily goal of `minutes` plans (new words and due reviews together).
 * Mirrors backend daily_plan.daily_target: max(5, round(minutes * 1.2)); tests/onboarding.test.mjs
 * checks that the two agree. Shown only as an estimate, before an account exists.
 */
export function estimatedWordsPerDay(minutes: number): number {
  return Math.max(5, Math.round((minutes || RECOMMENDED_MINUTES) * 1.2));
}

/** The three onboarding stages (both flows: app/(auth)/get-started.tsx and app/onboarding.tsx). */
export const ONBOARDING_STAGES = ['english', 'goals', 'routine'] as const;
export type OnboardingStage = (typeof ONBOARDING_STAGES)[number];

/** Goals in the order onboarding shows them: the six main ones first, then the others. */
export const ONBOARDING_GOAL_ORDER: LearningGoal[] = ['everyday', 'academic', 'proficiency_test', 'professional',
  'speaking', 'reading', 'writing', 'study_abroad', 'career'];

export function defaultPreferences(): Preferences {
  return {
    country_code: null,
    interface_locale: 'en',
    learning_language: 'en',
    explanation_language: 'en',
    english_variant: 'international',
    timezone: null,
    timezone_mode: 'device',
    timezone_updated_at: null,
    time_format: 'auto',
    date_format: 'auto',
    week_start: 'auto',
    appearance: 'system',
    difficulty: 'balanced',
    learning_goals: [],
    notifications: { daily_reminder: false, review_reminder: false, streak_reminder: false, reminder_time: '19:00', permission: 'unknown' },
    regional_confirmed: false,
    onboarding_version: null,
  };
}

/** Defaults <- stored <- patch, ignoring unknown keys. */
export function mergePreferences(stored?: Partial<Preferences> | null, patch?: Partial<Preferences> | null): Preferences {
  const out = defaultPreferences();
  for (const src of [stored ?? {}, patch ?? {}]) {
    for (const [k, v] of Object.entries(src)) {
      if (!(k in out) || v === undefined) continue;
      if (k === 'notifications' && v && typeof v === 'object') {
        out.notifications = { ...out.notifications, ...(v as Partial<NotificationPrefs>) };
      } else {
        (out as Record<string, unknown>)[k] = v;
      }
    }
  }
  return out;
}

// ---- onboarding before sign-up --------------------------------------------------

/** Choices made in the pre-sign-up onboarding, kept on the device until the account exists. */
export type OnboardingDraft = {
  version: 2;
  country_code: string | null;
  interface_locale: InterfaceLocale;
  explanation_language: string;
  english_variant: EnglishVariant;
  learning_goals: LearningGoal[];
  /** CEFR level the learner chose; null or absent = "Not sure" (and drafts saved before levels were asked). */
  level?: OnboardingLevel | null;
  daily_minutes: number;
  notifications: Pick<NotificationPrefs, 'daily_reminder' | 'review_reminder' | 'streak_reminder'>;
  timezone: string | null;
  /** Step to resume at after the app was closed during onboarding. */
  step?: number;
  completed_at: number | null;
};

export function newDraft(interfaceLocale: InterfaceLocale = 'en', timezone: string | null = null): OnboardingDraft {
  return {
    version: 2,
    country_code: null,
    interface_locale: interfaceLocale,
    explanation_language: 'en',
    english_variant: 'international',
    learning_goals: [],
    level: null,
    daily_minutes: RECOMMENDED_MINUTES,
    // Off by default: reminders are not sent yet, so nothing is switched on for the user.
    notifications: { daily_reminder: false, review_reminder: false, streak_reminder: false },
    timezone,
    completed_at: null,
  };
}

/** Goal -> onboarding "reason" the profile API accepts (backend preferences.GOAL_TO_REASON). */
const GOAL_TO_REASON: Record<LearningGoal, string> = {
  everyday: 'Everyday English', speaking: 'Everyday English', professional: 'Career', study_abroad: 'Study abroad',
  academic: 'Academic English', reading: 'Everyday English', writing: 'Academic English',
  proficiency_test: 'English test', career: 'Career',
};

/** POST /api/onboarding body for a finished draft (the server validates everything again). */
export function draftToOnboardingBody(d: OnboardingDraft) {
  const reason = d.learning_goals.length ? GOAL_TO_REASON[d.learning_goals[0]] : 'Everyday English';
  const preferences: Partial<Preferences> = {
    interface_locale: d.interface_locale,
    explanation_language: d.explanation_language,
    english_variant: d.english_variant,
    learning_goals: d.learning_goals,
    // Reminders are not implemented: never store them as on, even from an older draft (Phase 7.2).
    notifications: { ...defaultPreferences().notifications },
    regional_confirmed: true,
    onboarding_version: 2,
  };
  if (d.country_code) preferences.country_code = d.country_code;
  if (d.timezone) preferences.timezone = d.timezone;
  // "Not sure" (or a draft from before levels were asked) starts at B1, as it always has.
  const level: OnboardingLevel = isLevel(d.level) ? d.level : 'B1';
  const daily_minutes = (DAILY_MINUTES as readonly number[]).includes(d.daily_minutes) ? d.daily_minutes : RECOMMENDED_MINUTES;
  return { reason, level, daily_minutes, preferences };
}

/** A finished draft is applied once after sign-up; an unfinished or stale one is ignored. */
export function usableDraft(d: unknown, now = Date.now()): d is OnboardingDraft {
  const x = d as OnboardingDraft | null;
  return !!x && x.version === 2 && typeof x.completed_at === 'number' && now - x.completed_at < 7 * 24 * 3600 * 1000;
}

export const PREFERENCES_KEY = 'vocabist.preferences';
export const DRAFT_KEY = 'vocabist.onboardingDraft';
export const SETUP_DISMISSED_KEY = 'vocabist.regionalSetupDismissed';
