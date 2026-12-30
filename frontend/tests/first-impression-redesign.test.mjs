// First-impression, onboarding, registration/login, and first-dashboard redesign tests.
// Plain Node, no network.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  emailError,
  isEmailAlreadyRegistered,
  loginFormValid,
  loginPasswordError,
  MAX_PASSWORD_BYTES,
  MIN_PASSWORD_LENGTH,
  nameError,
  passwordRequirements,
  registerFormValid,
  registerPasswordError,
} from '../src/auth/authValidation.ts';
import {
  MAX_PASSWORD_BYTES as RESET_MAX_BYTES,
  MIN_PASSWORD_LENGTH as RESET_MIN_LEN,
} from '../src/auth/passwordReset.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('auth validation enforces name, email, and backend-aligned password limits', () => {
  assert.equal(MIN_PASSWORD_LENGTH, RESET_MIN_LEN);
  assert.equal(MAX_PASSWORD_BYTES, RESET_MAX_BYTES);
  assert.equal(nameError(''), 'Enter your name.');
  assert.equal(nameError('   '), 'Enter your name.');
  assert.equal(nameError('a'.repeat(101)), 'Name is too long (maximum 100 characters).');
  assert.equal(nameError('Aarav Mehta'), null);

  assert.equal(emailError(''), 'Enter your email address.');
  assert.equal(emailError('not-an-email'), 'Enter a valid email address.');
  assert.equal(emailError('aarav@example.com'), null);

  assert.equal(loginPasswordError(''), 'Enter your password.');
  assert.equal(loginPasswordError('x'), null);

  assert.equal(registerPasswordError(''), 'Create a password.');
  assert.equal(registerPasswordError('12345'), `Use at least ${MIN_PASSWORD_LENGTH} characters.`);
  assert.equal(registerPasswordError('a'.repeat(MAX_PASSWORD_BYTES + 1)), 'Password is too long. Use a shorter one.');
  assert.equal(registerPasswordError('secret1'), null);
  assert.equal(registerPasswordError('é'.repeat(37)), 'Password is too long. Use a shorter one.'); // 74 UTF-8 bytes

  const reqsEmpty = passwordRequirements('');
  assert.equal(reqsEmpty.every((r) => !r.met), true);
  const reqsShort = passwordRequirements('abc');
  assert.equal(reqsShort.find((r) => r.id === 'length')?.met, false);
  assert.equal(reqsShort.find((r) => r.id === 'maxBytes')?.met, true);
  const reqsOk = passwordRequirements('vocabist123');
  assert.equal(reqsOk.every((r) => r.met), true);

  assert.equal(loginFormValid('', 'secret'), false);
  assert.equal(loginFormValid('a@b.com', ''), false);
  assert.equal(loginFormValid('a@b.com', 'pw'), true);

  assert.equal(registerFormValid('Aarav', 'a@b.com', '12345'), false);
  assert.equal(registerFormValid('', 'a@b.com', '123456'), false);
  assert.equal(registerFormValid('Aarav', 'bad', '123456'), false);
  assert.equal(registerFormValid('Aarav', 'a@b.com', '123456'), true);

  assert.equal(isEmailAlreadyRegistered(409, 'Conflict'), true);
  assert.equal(isEmailAlreadyRegistered(400, 'Email already registered'), true);
  assert.equal(isEmailAlreadyRegistered(401, 'Invalid credentials'), false);
});

test('Input provides accessible password toggle, ref forwarding, and live-region errors', () => {
  const input = src('src/components/Input.tsx');
  assert.match(input, /accessibilityRole="button"/);
  assert.match(input, /accessibilityLabel=\{hidden \? 'Show password' : 'Hide password'\}/);
  assert.match(input, /ref=\{ref\}/);
  assert.match(input, /accessibilityLiveRegion="polite"/);
});

test('register and login prevent duplicate submissions, chain focus, and gate Google auth cleanly', () => {
  const reg = src('app/(auth)/register.tsx');
  const login = src('app/(auth)/login.tsx');

  for (const [name, s] of [['register', reg], ['login', login]]) {
    assert.match(s, /submittingRef\.current \|\| loading/, `${name}: missing duplicate-submit guard`);
    assert.match(s, /passwordRef\.current\?\.focus\(\)/, `${name}: missing keyboard focus chain`);
    assert.match(s, /<InlineNotice/, `${name}: missing inline error notice`);
    assert.match(s, /<GoogleSignInButton onAvailabilityChange=\{setGoogleAvailable\} \/>/, `${name}: missing gated Google button`);
    assert.match(s, /\{googleAvailable \? \(/, `${name}: divider must only show when Google is enabled`);
  }

  assert.match(reg, /testID="register-saved-plan"/);
  assert.match(reg, /testID="password-requirements"/);
  assert.match(reg, /\/legal\/terms/);
  assert.match(reg, /\/legal\/privacy/);
  assert.match(reg, /verify your email address/i);
});

test('welcome replaces the mountain and editorial artwork with the Playful Precision WelcomeArtwork', () => {
  const art = src('src/components/welcome/WelcomeArt.tsx');
  const welcome = src('app/(auth)/welcome.tsx');
  assert.doesNotMatch(art, /LexiconArtwork|SunriseIllustration|LinearGradient|far range|rising sun/i);
  assert.match(art, /export function WelcomeArtwork/);
  assert.match(welcome, /<WelcomeArtwork width=\{art\.width\} height=\{art\.height\}/);
});

test('onboarding uses compact grids, grouped language card, and a live plan summary', () => {
  const stages = src('src/components/onboarding/OnboardingStages.tsx');
  assert.match(stages, /function LevelTile/);
  assert.match(stages, /function GoalTile/);
  assert.match(stages, /function PaceTile/);
  assert.match(stages, /testID="onb-plan-summary"/);
  assert.match(stages, /styles\.groupCard/);
});

test('first-time dashboard integrates real preferences and explains how Vocabist works', () => {
  const home = src('app/(tabs)/home.tsx');
  const card = src('src/components/learning/DailyGoalCard.tsx');
  const guide = src('src/components/learning/FirstSessionGuide.tsx');

  assert.match(home, /<FirstSessionGuide \/>/);
  assert.match(home, /testID="home-first-session-guide"/);
  assert.match(home, /planTags=\{firstSessionTags\}/);
  assert.match(home, /isNew=\{isNew\}/);
  assert.match(home, /summaryQ\.isLoading \|\| \(planQ\.isLoading && !m\)/);
  assert.match(card, /testID="first-session-tags"/);
  assert.match(card, /Your first session · Ready/);
  assert.match(guide, /Learn words in context/);
  assert.match(guide, /Review at the right moment/);
  assert.match(guide, /Build steady recall/);
});
