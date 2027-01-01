// Regression tests for Signup & Onboarding UX, reliability and personalisation improvements.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { suggestedCountry, suggestedCountryDetail } from '../src/i18n/countries.ts';
import { PLACEMENT_DISCLAIMER, PLACEMENT_QUESTIONS, scorePlacement } from '../src/utils/placementCheck.ts';
import { passwordRequirements } from '../src/auth/authValidation.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('1. timezone-aware country suggestion avoids unexplained US default without hardcoding India', () => {
  // India device with OS language set to en-US should suggest IN from timezone.
  assert.deepEqual(suggestedCountryDetail(['en-US'], 'Asia/Kolkata'), { code: 'IN', source: 'timezone' });
  assert.equal(suggestedCountry(['en-US'], 'Asia/Kolkata'), 'IN');
  // Other countries work the same way (never hardcoded to India).
  assert.deepEqual(suggestedCountryDetail(['en-US'], 'Europe/London'), { code: 'GB', source: 'timezone' });
  assert.deepEqual(suggestedCountryDetail(['en-US'], 'Australia/Sydney'), { code: 'AU', source: 'timezone' });
  // Without timezone, falls back to device locale tag; with neither, returns null.
  assert.deepEqual(suggestedCountryDetail(['en-US'], null), { code: 'US', source: 'locale' });
  assert.equal(suggestedCountryDetail(['fr'], null), null);
});

test('2. register, login, and forgot-password handle loading labels, timeouts, back nav, and password policy', () => {
  assert.match(src('src/components/Button.tsx'), /loadingLabel\?: string/);
  assert.match(src('src/auth/AuthContext.tsx'), /\/auth\/register[\s\S]{0,120}timeoutMs: 25_000/);
  assert.match(src('src/auth/AuthContext.tsx'), /\/auth\/login[\s\S]{0,120}timeoutMs: 25_000/);

  const reg = src('app/(auth)/register.tsx');
  assert.match(reg, /loadingLabel=\{slowSignup \? 'Still creating account…' : 'Creating account…'\}/);
  assert.match(reg, /testID="register-slow-note"/);
  assert.match(reg, /e\.code === 'timeout'/);
  assert.match(reg, /clearTimeout\(slowTimerRef\.current\)/);

  const login = src('app/(auth)/login.tsx');
  assert.match(login, /loadingLabel="Logging in…"/);

  const fp = src('app/(auth)/forgot-password.tsx');
  assert.match(fp, /submittingRef\.current \|\| loading/);
  assert.match(fp, /router\.canGoBack\(\) \? router\.back\(\) : toLogin\(\)/);
  assert.match(fp, /loadingLabel="Sending link…"/);
  assert.match(fp, /testID="reset-to-login-link"/);

  const maxReq = passwordRequirements('abc').find((r) => r.id === 'maxBytes');
  assert.match(maxReq?.label ?? '', /72/);
});

test('3. optional 1-minute English placement check is pure, unambiguous, and disclaims certification', () => {
  assert.equal(PLACEMENT_QUESTIONS.length, 5);
  assert.match(PLACEMENT_DISCLAIMER, /not a formal CEFR certificate/i);
  for (const q of PLACEMENT_QUESTIONS) {
    assert.equal(q.options.length, 4);
    assert.ok(q.answerIndex >= 0 && q.answerIndex < 4);
    assert.equal(new Set(q.options).size, 4);
  }
  assert.equal(scorePlacement({}).suggestedLevel, 'A2');
  const allRight = Object.fromEntries(PLACEMENT_QUESTIONS.map((q) => [q.id, q.answerIndex]));
  assert.equal(scorePlacement(allRight).suggestedLevel, 'C1');
  const twoRight = { p1: 0, p2: 1, p3: 0, p4: 0, p5: 1 };
  assert.equal(scorePlacement(twoRight).suggestedLevel, 'B1');
  const fourRight = { p1: 0, p2: 1, p3: 2, p4: 1, p5: 1 };
  assert.equal(scorePlacement(fourRight).suggestedLevel, 'B2');
});

test('4. onboarding stages expose quick check, suggestion reason, timezone row, goal names, and reviews+new note', () => {
  const st = src('src/components/onboarding/OnboardingStages.tsx');
  assert.match(st, /testID="onb-quick-check-toggle"/);
  assert.match(st, /testID="onb-timezone-row"/);
  assert.match(st, /Suggested from your device time zone/);
  assert.match(st, /value\.learning_goals\.map\(\(g\) => t\(`goal\.\$\{g\}` as MessageKey\)\)\.join\(', '\)/);
  assert.match(st, /words\/day \(reviews \+ new\)/);
  assert.match(src('src/i18n/messages/en.ts'), /Audio uses US or UK recordings/);
  assert.match(src('src/i18n/messages/en.ts'), /'onb\.routine\.words': 'About \{count\} words\/day \(reviews \+ new\)'/);
});

test('5. onboarding saves, reloads preferences, shows Raman welcome summary, and keeps progressbar a11y', () => {
  const o = src('app/onboarding.tsx');
  assert.match(o, /testID="onboarding-welcome"/);
  assert.match(o, /<RamanMascot[\s\S]{0,120}state="greeting"/);
  assert.match(o, /build your vocabulary one word at a time/i);
  assert.match(o, /testID="onboarding-welcome-summary"/);
  assert.match(o, /testID="onboarding-enter-home"/);
  assert.match(o, /reloadPrefs\(\)/);
  assert.match(o, /storage\.setJSON\(DRAFT_KEY, \{ \.\.\.choices, timezone: tz, step \}\)/);
  assert.match(o, /accessibilityRole="progressbar"/);
  assert.match(src('app/(auth)/get-started.tsx'), /accessibilityRole="progressbar"/);
  assert.match(src('src/i18n/PreferencesProvider.tsx'), /reload: \(\) => Promise<void>/);
});

test('6. Home first-use experience includes selected goal tag, loading label, and offline guide fallback', () => {
  const h = src('app/(tabs)/home.tsx');
  assert.match(h, /Preparing today&apos;s journey…/);
  assert.match(h, /testID="home-offline-guide"/);
  assert.match(h, /prefs\.learning_goals\.length > 0/);
});
