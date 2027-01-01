// Phase 7.2: preference saves (rollback, ordering, honest errors), word lookup states,
// one explanation-language setting, honest reminders. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mergePreferences, draftToOnboardingBody, newDraft } from '../src/i18n/preferences.ts';
import {
  applyConfirmed, markFields, patchFields, rollback, saveErrorKind,
} from '../src/i18n/prefsSync.ts';
import { saveErrorKey } from '../src/i18n/prefsMessages.ts';
import EN from '../src/i18n/messages/en.ts';
import { lookupErrorMessage, lookupToken, sourceNote, viewFromResult } from '../src/utils/wordLookup.ts';
import { panelLanguage } from '../src/utils/translateLanguage.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('a failed save goes back to the confirmed value (no false success)', () => {
  const confirmed = mergePreferences({ country_code: 'IN', english_variant: 'british' });
  const shown = mergePreferences(confirmed, { country_code: 'DE' });
  let seq = markFields({}, patchFields({ country_code: 'DE' }), 1);
  const after = rollback(shown, confirmed, ['country_code'], seq, 1);
  assert.equal(after.country_code, 'IN');
  assert.equal(after.english_variant, 'british');
  // a newer change of the same field is not undone by the older failure
  seq = markFields(seq, ['country_code'], 2);
  assert.equal(rollback(mergePreferences(confirmed, { country_code: 'FR' }), confirmed, ['country_code'], seq, 1).country_code, 'FR');
});

test('an older server answer never overwrites a newer choice', () => {
  const current = mergePreferences({ timezone_mode: 'manual', timezone: 'Asia/Tokyo', time_format: '24h' });
  const server = mergePreferences({ timezone_mode: 'manual', timezone: 'Europe/Paris', time_format: '24h' });
  const seq = markFields(markFields({}, ['timezone', 'timezone_mode'], 1), ['timezone'], 2);
  const shown = applyConfirmed(current, server, seq, 1);
  assert.equal(shown.timezone, 'Asia/Tokyo');          // request 2 is still on its way
  assert.equal(shown.timezone_mode, 'manual');
  assert.equal(applyConfirmed(current, server, seq, 2).timezone, 'Europe/Paris');
  assert.deepEqual(patchFields({}, 15), ['daily_minutes']);
});

test('save errors say what happened (an old API is not "check your connection")', () => {
  assert.equal(saveErrorKind({ network: true }), 'offline');
  assert.equal(saveErrorKind({ network: true, code: 'timeout' }), 'timeout');
  assert.equal(saveErrorKind({ status: 404 }), 'outdated_server');
  assert.equal(saveErrorKind({ status: 405 }), 'outdated_server');
  assert.equal(saveErrorKind({ status: 422 }), 'invalid');
  assert.equal(saveErrorKind({ status: 401 }), 'signed_out');
  assert.equal(saveErrorKind({ status: 503 }), 'server');
  for (const k of ['offline', 'timeout', 'outdated_server', 'invalid', 'signed_out', 'server']) {
    const key = saveErrorKey(k);
    assert.ok(EN[key], key);
    assert.match(EN[key], /^Not saved/);
  }
  assert.match(EN['prefs.saveError.outdated'], /doesn't support/);
});

test('the preferences screen and provider roll back and offer Try again', () => {
  const p = src('app/preferences.tsx');
  assert.match(p, /testID="prefs-save-error"/);
  assert.match(p, /testID: 'prefs-retry'/);
  assert.doesNotMatch(p, /toast\.show\(t\('prefs\.saveError'\)/);
  assert.match(p, /if \(await save\(\{ regional_confirmed: true/);   // setup only closes once saved
  const prov = src('src/i18n/PreferencesProvider.tsx');
  assert.match(prov, /show\(rollback\(shown\.current, confirmed\.current, fields, seq\.current, id\)\)/);
  assert.match(prov, /throw new PreferenceSaveError/);
  assert.doesNotMatch(prov, /applySideEffects\(p\)/);                 // loading never resets the accent
});

test('reminders are honest: only enabled after OS grant, denied resets to off, onboarding stays off', () => {
  const p = src('app/preferences.tsx');
  assert.match(p, /if \(res\.status === 'permission_denied' \|\| res\.status === 'permission_required'\)[\s\S]{0,220}daily_reminder: false/);
  assert.match(p, /if \(res\.status === 'synced'\)[\s\S]{0,120}permission: 'granted'/);
  assert.doesNotMatch(p, /onValueChange=\{\(v\) => save\(\{ notifications/);
  assert.doesNotMatch(src('app/(auth)/get-started.tsx'), /'notify'/);
  const d = { ...newDraft(), notifications: { daily_reminder: true, review_reminder: true, streak_reminder: true }, completed_at: 1 };
  const n = draftToOnboardingBody(d).preferences.notifications;
  assert.equal(n.daily_reminder || n.review_reminder || n.streak_reminder, false);
});

test('one explanation-language setting (the old device-only one is a read-only fallback)', () => {
  assert.equal(panelLanguage('fr', 'hi', ['hi', 'fr']), 'fr');
  assert.equal(panelLanguage('en', 'hi', ['hi', 'fr']), 'hi');
  assert.equal(panelLanguage('nl', null, ['hi', 'fr']), null);
  assert.equal(panelLanguage('en', 'en', ['hi']), null);
  const prof = src('app/settings/learning.tsx');                      // moved from Profile (WP4)
  for (const f of ['app/(tabs)/profile.tsx', 'app/settings/learning.tsx']) {
    assert.doesNotMatch(src(f), /vocabist\.translationLanguage|Translation language/, f);
  }
  assert.match(prof, /title="Explain meanings in"/);
  const panel = src('src/components/TranslatePanel.tsx');
  assert.match(panel, /update\(\{ explanation_language: code \}\)/);
  assert.doesNotMatch(panel, /storage\.setItem/);
});

test('word lookup: no endless spinner, errors are not "not found", nothing invented', () => {
  assert.equal(lookupToken('Habits,'), 'habits');
  assert.equal(lookupToken('an'), null);
  assert.equal(viewFromResult('x', { found: false, headword: 'x', simple_definition: null, in_bank: false }).kind, 'not_found');
  assert.equal(viewFromResult('x', { found: true, headword: 'x', simple_definition: '  ', in_bank: false }).kind, 'not_found');
  assert.equal(viewFromResult('x', { found: true, headword: 'x', simple_definition: 'a thing', in_bank: false }).kind, 'found');
  assert.match(lookupErrorMessage({ network: true, code: 'timeout' }), /too long/);
  assert.match(lookupErrorMessage({ network: true }), /offline/);
  assert.match(lookupErrorMessage({ status: 500 }), /try again/);
  assert.match(sourceNote('ai'), /Machine-written/);
  assert.equal(sourceNote('vocabist'), null);
  const r = src('app/read/[id].tsx');
  assert.match(r, /timeoutMs: LOOKUP_TIMEOUT_MS/);
  assert.match(r, /testID="reader-lookup-retry"/);
  assert.match(r, /if \(reqId\.current === id\) setView/);          // late answers are ignored
  assert.match(r, /useEffect\(\(\) => \(\) => \{ reqId\.current = -1; \}, \[\]\)/);
  assert.doesNotMatch(r, /setLookup\(\{ in_bank: false, found: false/);   // a failure is not "no definition"
});
