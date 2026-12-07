// Password reset (mobile side): validation helpers, routing and screen wiring.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  MAX_PASSWORD_BYTES,
  emailError,
  newPasswordErrors,
  normalizeEmail,
  parseResetToken,
  passwordFormValid,
  resendWait,
  utf8Length,
} from '../src/auth/passwordReset.ts';
import { ROUTE_HOME, routeFor } from '../src/startup/startup.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('email validation and normalisation', () => {
  assert.equal(emailError(''), 'Enter your email address.');
  assert.equal(emailError('   '), 'Enter your email address.');
  assert.equal(emailError('nope'), 'Enter a valid email address.');
  assert.equal(emailError('a@b'), 'Enter a valid email address.');
  assert.equal(emailError(' Learner@Example.org '), null);
  assert.equal(normalizeEmail(' Learner@Example.ORG '), 'learner@example.org');
});

test('new password rules match the server (8 chars, 72 UTF-8 bytes, confirmation)', () => {
  assert.deepEqual(newPasswordErrors('', ''), { password: 'Enter a new password.', confirm: 'Type the new password again.' });
  assert.equal(newPasswordErrors('1234567', '1234567').password, 'Use at least 8 characters.');
  assert.equal(newPasswordErrors('abcdefgh', 'abcdefgi').confirm, 'The passwords do not match.');
  assert.equal(passwordFormValid('abcdefgh', 'abcdefgh'), true);
  assert.equal(passwordFormValid('a'.repeat(72), 'a'.repeat(72)), true);
  assert.equal(passwordFormValid('a'.repeat(73), 'a'.repeat(73)), false);
  // 36 x 'é' = 72 bytes (allowed); 37 = 74 bytes (rejected), as in backend/passwords.py
  assert.equal(utf8Length('é'.repeat(36)), MAX_PASSWORD_BYTES);
  assert.equal(passwordFormValid('é'.repeat(36), 'é'.repeat(36)), true);
  assert.equal(passwordFormValid('é'.repeat(37), 'é'.repeat(37)), false);
  assert.equal(utf8Length('😀'), 4);
});

test('reset token parameter parsing', () => {
  const t = 'Abc_def-1234567890xyzABCDEFGHIJKLMNOPQRSTUV';
  assert.equal(parseResetToken(t), t);
  assert.equal(parseResetToken([t, 'other']), t);
  assert.equal(parseResetToken(` ${t} `), t);
  for (const bad of [undefined, null, '', 'short', 'has space in it but is long enough', 'x'.repeat(513), '<script>alert(1)</script>xx']) {
    assert.equal(parseResetToken(bad), null, String(bad));
  }
});

test('resend cooldown', () => {
  assert.equal(resendWait(null, 1000), 0);
  assert.equal(resendWait(0, 0), 60);
  assert.equal(resendWait(0, 59_001), 1);
  assert.equal(resendWait(0, 60_000), 0);
  assert.equal(resendWait(0, 10_000, 30), 20);
});

test('routing: reset screen stays open for signed-in users; other auth screens still redirect', () => {
  const user = { onboarded: true };
  assert.equal(routeFor('ready', user, '(auth)', 'reset-password'), null);
  assert.equal(routeFor('ready', null, '(auth)', 'reset-password'), null);
  assert.equal(routeFor('ready', user, '(auth)', 'forgot-password'), ROUTE_HOME);
  assert.equal(routeFor('ready', user, '(auth)', 'login'), ROUTE_HOME);
  assert.equal(routeFor('ready', null, '(auth)', 'forgot-password'), null);
});

test('login screen links to Forgot password and passes the typed email', () => {
  const login = src('app/(auth)/login.tsx');
  assert.match(login, /testID="forgot-password-link"/);
  assert.match(login, />Forgot password\?</);
  assert.match(login, /pathname: '\/\(auth\)\/forgot-password'/);
  // The link sits with the password field, before the Log in button.
  assert.ok(login.indexOf('forgot-password-link') > login.indexOf('password-input'));
  assert.ok(login.indexOf('forgot-password-link') < login.indexOf('login-submit-button'));
});

test('screens call the reset endpoints through the shared client, unauthenticated', () => {
  const forgot = src('app/(auth)/forgot-password.tsx');
  const reset = src('app/(auth)/reset-password.tsx');
  assert.match(forgot, /api\('\/auth\/password-reset\/request', \{\s*method: 'POST', auth: false/);
  assert.match(reset, /'\/auth\/password-reset\/validate', \{\s*method: 'POST', auth: false/);
  assert.match(reset, /api\('\/auth\/password-reset\/confirm', \{\s*method: 'POST', auth: false/);
  for (const s of [forgot, reset]) {
    assert.ok(!/fetch\(/.test(s), 'no second HTTP client');
    assert.ok(!/console\.(log|warn|error)/.test(s), 'no logging on these screens');
  }
  const layout = src('app/(auth)/_layout.tsx');
  assert.match(layout, /name="forgot-password"/);
  assert.match(layout, /name="reset-password"/);
});

test('reset screen: network failure is not treated as an invalid link; success signs out locally', () => {
  const reset = src('app/(auth)/reset-password.tsx');
  assert.match(reset, /setPhase\('offline'\)/);
  assert.match(reset, /e\.status === 400\) setPhase\('invalid'\)/);
  assert.match(reset, /if \(user\) await signOut\(\)/);
});
