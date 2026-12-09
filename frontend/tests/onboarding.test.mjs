// Phase 2: one three-stage onboarding (Your English, Your goals, Your routine) shared by the
// pre-sign-up and post-sign-up entry points; every stage can be passed; choices are recorded once.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  DAILY_MINUTES, draftToOnboardingBody, estimatedWordsPerDay, LEARNING_GOALS, newDraft, ONBOARDING_GOAL_ORDER,
  ONBOARDING_LEVELS, ONBOARDING_STAGES, RECOMMENDED_MINUTES, usableDraft,
} from '../src/i18n/preferences.ts';
import { CEFR_LEVELS, DEFAULT_LEVEL, LEVEL_DESCRIPTIONS, LEVEL_NAMES } from '../src/utils/cefr.ts';
import { routeFor } from '../src/startup/startup.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const backend = (p) => readFileSync(new URL(`../../backend/${p}`, import.meta.url), 'utf8');
const finished = (patch = {}) => ({ ...newDraft('en', 'Europe/Madrid'), ...patch, completed_at: Date.now() });

test('three stages, in order, shown as "Step N of 3" in both flows', () => {
  assert.deepEqual([...ONBOARDING_STAGES], ['english', 'goals', 'routine']);
  for (const f of ['app/(auth)/get-started.tsx', 'app/onboarding.tsx']) {
    const s = src(f);
    assert.match(s, /<OnboardingStages /, f);
    assert.match(s, /t\('common\.stepOf', \{ current: step \+ 1, total: (STEPS|ONBOARDING_STAGES)\.length \}\)/, f);
  }
  // the old post-sign-up questions (reasons grid, exam, timeline) are gone: one set of questions
  assert.doesNotMatch(src('app/onboarding.tsx'), /REASONS|TIMELINES|EXAMS/);
});

test('1. a new user who answers everything: the body carries every choice', () => {
  const b = draftToOnboardingBody(finished({
    level: 'C1', english_variant: 'british', explanation_language: 'es', interface_locale: 'es',
    country_code: 'ES', learning_goals: ['professional', 'speaking'], daily_minutes: 15,
  }));
  assert.equal(b.level, 'C1');
  assert.equal(b.daily_minutes, 15);
  assert.equal(b.reason, 'Career');
  assert.equal(b.preferences.english_variant, 'british');
  assert.equal(b.preferences.explanation_language, 'es');
  assert.equal(b.preferences.interface_locale, 'es');
  assert.equal(b.preferences.country_code, 'ES');
  assert.deepEqual(b.preferences.learning_goals, ['professional', 'speaking']);
  assert.equal(b.preferences.onboarding_version, 2);
});

test('2. a new user who skips everything optional: sensible defaults, nothing invented', () => {
  const b = draftToOnboardingBody(finished());
  assert.equal(b.level, DEFAULT_LEVEL);                     // "Not sure" starts at B1
  assert.equal(b.reason, 'Everyday English');
  assert.equal(b.daily_minutes, RECOMMENDED_MINUTES);
  assert.deepEqual(b.preferences.learning_goals, []);
  assert.equal('country_code' in b.preferences, false);    // no country unless chosen
  assert.equal(b.preferences.notifications.daily_reminder, false);
});

test('3. English level: the six CEFR levels and "Not sure", with names and descriptions', () => {
  assert.deepEqual([...CEFR_LEVELS], [...ONBOARDING_LEVELS]);
  for (const l of CEFR_LEVELS) {
    assert.ok(LEVEL_NAMES[l] && LEVEL_DESCRIPTIONS[l].length > 20, l);
    assert.equal(draftToOnboardingBody(finished({ level: l })).level, l);
  }
  assert.equal(draftToOnboardingBody(finished({ level: 'Z9' })).level, 'B1');   // anything else: not sure
  const st = src('src/components/onboarding/OnboardingStages.tsx');
  assert.match(st, /testID="onb-level-notsure"/);
  assert.match(st, /subtitle=\{LEVEL_DESCRIPTIONS\[lv\]\}/);
  // the server's level browsing accepts exactly these codes
  assert.match(backend('server.py'), /ref\.upper\(\) in \("A1", "A2", "B1", "B2", "C1", "C2"\)/);
});

test('a draft saved before levels were asked (older app) still applies, at B1', () => {
  const old = { ...newDraft(), completed_at: Date.now() };
  delete old.level;
  assert.ok(usableDraft(old));
  assert.equal(draftToOnboardingBody(old).level, 'B1');
  // an old 6-step draft resumes inside the 3 stages
  assert.match(src('app/(auth)/get-started.tsx'), /setStep\(Math\.max\(0, Math\.min\(d\.step, STEPS\.length - 1\)\)\)/);
});

test('4. existing, onboarded users are never sent through onboarding again', () => {
  assert.equal(routeFor('ready', { onboarded: true }, '(tabs)'), null);
  assert.equal(routeFor('ready', { onboarded: true }, 'onboarding'), '/(tabs)/home');
  assert.equal(routeFor('ready', { onboarded: false }, '(tabs)'), '/onboarding');
});

test('5. existing preferences are kept: the form starts from them and the server merges', () => {
  const o = src('app/onboarding.tsx');
  for (const k of ['explanation_language', 'english_variant', 'country_code', 'learning_goals']) {
    assert.match(o, new RegExp(`${k}: prefs\\.${k}`), k);
  }
  assert.match(backend('server.py'), /extra\["preferences"\] = \{\*\*\(prof0\.get\("preferences"\) or \{\}\), \*\*patch\}/);
});

test('6. app language and explanation language are separate questions and both persist', () => {
  const st = src('src/components/onboarding/OnboardingStages.tsx');
  assert.match(st, /t\('language\.interface'\)/);
  assert.match(st, /t\('language\.explanation'\)/);
  assert.match(st, /onChange\(\{ interface_locale: code as InterfaceLocale \}\)/);
  assert.match(st, /onChange\(\{ explanation_language: code \}\)/);
});

test('7. daily goal: 5/10/15/20 offered with an estimate that matches the server; invalid values fall back', () => {
  assert.deepEqual([...DAILY_MINUTES], [5, 10, 15, 20]);
  const m = backend('daily_plan.py').match(/return max\((\d+), round\(\(daily_minutes or (\d+)\) \* ([\d.]+)\)\)/);
  assert.ok(m, 'daily_target formula not found');
  for (const mins of [5, 10, 15, 20, 30]) {
    assert.equal(estimatedWordsPerDay(mins), Math.max(Number(m[1]), Math.round(mins * Number(m[3]))), String(mins));
  }
  assert.equal(draftToOnboardingBody(finished({ daily_minutes: 20 })).daily_minutes, 20);
  assert.equal(draftToOnboardingBody(finished({ daily_minutes: 7 })).daily_minutes, RECOMMENDED_MINUTES);
});

test('8. account creation and sign-in routes are unchanged', () => {
  assert.match(src('app/(auth)/get-started.tsx'), /router\.push\('\/\(auth\)\/register' as Href\)/);
  assert.match(src('app/(auth)/welcome.tsx'), /router\.push\('\/\(auth\)\/login'\)/);
  assert.match(src('app/(auth)/_layout.tsx'), /name="get-started"/);
  assert.match(src('app/onboarding.tsx'), /router\.replace\('\/\(tabs\)\/home'\)/);
});

test('every existing goal is still offered, the six main ones first', () => {
  assert.deepEqual([...ONBOARDING_GOAL_ORDER].sort(), [...LEARNING_GOALS].sort());
  assert.deepEqual(ONBOARDING_GOAL_ORDER.slice(0, 6), ['everyday', 'academic', 'proficiency_test', 'professional', 'speaking', 'reading']);
});

test('9-10. small screens and large text: stages scroll, nothing truncates, buttons stay below', () => {
  const st = src('src/components/onboarding/OnboardingStages.tsx');
  assert.doesNotMatch(st, /numberOfLines/);
  assert.match(st, /minHeight: t\.layout\.minTouch \+ 8/);
  for (const f of ['app/(auth)/get-started.tsx', 'app/onboarding.tsx']) {
    const s = src(f);
    assert.match(s, /<ScrollView resetKey=\{step\}/, f);           // the stage scrolls; the footer stays
    assert.match(s, /paddingBottom: insets\.bottom \+ 16/, f);      // above the system navigation bar
  }
});
