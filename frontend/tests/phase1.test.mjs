// Phase 1 stabilisation: dataset parity, onboarding behaviour, honest labels, regional notes,
// formatting fallbacks and release configuration. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { appTranslationStatus, formatLongDate, formatShortDate, INTERFACE_LOCALES, resolveLocale } from '../src/i18n/core.ts';
import { COUNTRY_CODES, countryName, popularCountries, POPULAR_CODES, searchCountries } from '../src/i18n/countries.ts';
import { defaultPreferences, mergePreferences, newDraft } from '../src/i18n/preferences.ts';
import { regionalBlocks } from '../src/i18n/regional.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

// ---- countries: one dataset in the app, identical to the server's -----------------------------

function backendCodes() {
  const py = src('../backend/preferences.py');
  const block = py.slice(py.indexOf('ISO_COUNTRY_CODES = frozenset("""') + 'ISO_COUNTRY_CODES = frozenset("""'.length);
  return block.slice(0, block.indexOf('"""')).split(/\s+/).filter(Boolean);
}

test('app and server country codes are identical: 249 ISO 3166-1 codes plus XK, no duplicates', () => {
  const iso = backendCodes();
  assert.equal(iso.length, 249);
  assert.equal(new Set(iso).size, 249);
  assert.equal(COUNTRY_CODES.length, 250);
  assert.equal(new Set(COUNTRY_CODES).size, 250);
  assert.deepEqual([...COUNTRY_CODES].sort(), [...iso, 'XK'].sort());
  assert.match(src('../backend/preferences.py'), /COUNTRY_CODES = ISO_COUNTRY_CODES \| \{"XK"\}/);
});

test('every country has a display name in English and in each interface language', () => {
  for (const loc of INTERFACE_LOCALES.map((l) => l.code)) {
    for (const code of COUNTRY_CODES) {
      const n = countryName(code, loc);
      assert.ok(typeof n === 'string' && n.trim().length >= 2 && n !== code, `${loc}:${code} -> ${n}`);
    }
  }
});

test('search by ISO code, English name, localised name and without accents', () => {
  assert.equal(searchCountries('xk')[0].code, 'XK');
  assert.equal(searchCountries('Kosovo')[0].code, 'XK');
  assert.equal(searchCountries('reunion')[0].code, 'RE');
  assert.equal(searchCountries('curacao')[0].code, 'CW');
  assert.equal(searchCountries('Allemagne', 'fr')[0].code, 'DE');
  assert.equal(searchCountries('Spanien', 'de')[0].code, 'ES');
});

test('popular list: primary markets first, every entry a valid code, India not first', () => {
  assert.equal(POPULAR_CODES[0], 'US');
  assert.equal(new Set(POPULAR_CODES).size, POPULAR_CODES.length);
  for (const c of POPULAR_CODES) assert.ok(COUNTRY_CODES.includes(c), c);
  assert.notEqual(popularCountries()[0].code, 'IN');
});

// ---- onboarding behaviour ----------------------------------------------------------------------

test('defaults: English interface, International English, 10 minutes, device zone, reminders off', () => {
  const d = newDraft('en', 'Europe/Berlin');
  assert.equal(d.interface_locale, 'en');
  assert.equal(d.english_variant, 'international');
  assert.equal(d.daily_minutes, 10);
  assert.equal(d.timezone, 'Europe/Berlin');
  assert.deepEqual(d.notifications, { daily_reminder: false, review_reminder: false, streak_reminder: false });
  const p = defaultPreferences();
  assert.equal(p.timezone_mode, 'device');
  assert.equal(p.country_code, null);
});

test('nothing blocks onboarding: country and goals are optional, every stage can continue', () => {
  const g = src('app/(auth)/get-started.tsx');
  assert.match(g, /current === 'goals' && draft\.learning_goals\.length === 0 \? \(\s*<Pressable onPress=\{next\}[^>]*testID="onb-skip"/);
  assert.match(g, /<Button testID="onb-continue" label=\{t\('common\.continue'\)\} onPress=\{next\} \/>/);   // never disabled
  assert.doesNotMatch(g, /disabled=\{/);
  const o = src('app/onboarding.tsx');
  assert.match(o, /testID="onboarding-skip"/);
  assert.match(src('src/components/onboarding/OnboardingStages.tsx'), /t\('onb\.country'\)/);
});

test('onboarding resumes at the saved step after the app is closed', () => {
  const g = src('app/(auth)/get-started.tsx');
  assert.match(g, /if \(typeof d\.step === 'number'\) setStep\(Math\.max\(0, Math\.min\(d\.step, STEPS\.length - 1\)\)\);/);
  assert.match(g, /const goTo = \(s: number\) => \{[\s\S]{0,260}storage\.setJSON\(DRAFT_KEY, nextDraft\)/);
  assert.match(g, /const back = \(\) => \(step === 0 \?[\s\S]{0,120}: goTo\(step - 1\)\);/);
});

test('if applying the choices fails, the manual path still sends them, and drops them only on 422', () => {
  const o = src('app/onboarding.tsx');
  // the draft's choices become the form's values, so finishing here still sends them
  assert.match(o, /setChoices\(\{ \.\.\.draft, completed_at: null \}\);/);
  assert.match(o, /const body = draftToOnboardingBody\(\{ \.\.\.choices,/);
  assert.match(o, /if \(!\(e instanceof ApiError\) \|\| e\.status !== 422\) throw e;/);
  assert.match(o, /storage\.removeItem\(DRAFT_KEY\)/);
});

test('signing out clears this device copy of the preferences', () => {
  const p = src('src/i18n/PreferencesProvider.tsx');
  assert.match(p, /if \(!userId\) \{\s*if \(hadUser\.current\) \{[\s\S]{0,700}storage\.removeItem\(PREFERENCES_KEY\)/);
});

test('the Germany combination is kept exactly on the device as well', () => {
  const combo = { country_code: 'DE', interface_locale: 'en', explanation_language: 'de', learning_language: 'en',
    english_variant: 'american', timezone_mode: 'manual', timezone: 'Europe/Berlin' };
  const p = mergePreferences(null, combo);
  for (const [k, v] of Object.entries(combo)) assert.equal(p[k], v, k);
  const p2 = mergePreferences(p, { country_code: 'US' });
  assert.equal(p2.english_variant, 'american');
  assert.equal(p2.explanation_language, 'de');
  assert.equal(p2.timezone, 'Europe/Berlin');
});

// ---- honest labels ---------------------------------------------------------------------------

test('only English is shown as complete; every other language says "Partly translated"', () => {
  assert.equal(appTranslationStatus('en'), 'complete');
  for (const l of INTERFACE_LOCALES.filter((x) => x.code !== 'en')) assert.equal(appTranslationStatus(l.code), 'partial', l.code);
  for (const f of ['src/components/onboarding/OnboardingStages.tsx', 'app/preferences.tsx']) {
    const s = src(f);
    assert.match(s, /appTranslationStatus\(l\.code\) === 'partial'/, f);
    assert.ok(!/coverage\(DICTIONARIES/.test(s), `${f} must not use dictionary coverage as the user-facing label`);
  }
});

test('settings that would only store a value are not offered; nothing asks for notification permission', () => {
  const p = src('app/preferences.tsx');
  // Product-quality Phase 1: a setting appears active only when it works. Week start and
  // difficulty have no effect yet: they cannot be chosen or saved. Appearance works since the
  // Phase 9 addendum (light, dark, system; owner-approved), so it can be chosen.
  assert.match(p, /save\(\{ appearance: a \}\)/);
  assert.match(p, /testID=\{`pref-appearance-\$\{a\}`\}/);
  assert.doesNotMatch(p, /save\(\{ week_start|save\(\{ difficulty/);
  assert.doesNotMatch(p, /pref-week-\$\{|pref-difficulty-\$\{|savedNotActive/);
  assert.match(p, /testID="pref-date-note"/);
  // Phase 7.2: reminders are shown off and disabled, with a note; nothing can switch them on
  assert.match(p, /t\('prefs\.notifyUnavailable'\)/);
  assert.match(p, /testID=\{`pref-notify-\$\{k\}`\} value=\{false\} disabled/);
  assert.doesNotMatch(p, /notifications: \{ \.\.\.prefs\.notifications/);
  for (const f of ['app/preferences.tsx', 'app/(auth)/get-started.tsx', 'src/i18n/PreferencesProvider.tsx']) {
    assert.ok(!/expo-notifications|requestPermissionsAsync/.test(src(f)), f);
  }
  assert.ok(!/"expo-notifications"/.test(src('package.json')));
});

// ---- regional English on the word page ----------------------------------------------------------

const SPELLING = { kind: 'spelling', forms: { american: 'color', british: 'colour', canadian: 'colour', australian: 'colour' }, note: null };
const VOCAB = { kind: 'vocabulary', forms: { american: 'apartment', british: 'flat' }, note: null };

test('regional notes: both forms shown, the learner\'s variant marked, nothing invented', () => {
  const b = regionalBlocks({ entries: [SPELLING, VOCAB] }, 'british');
  assert.deepEqual(b.map((x) => x.kind), ['spelling', 'vocabulary']);
  assert.deepEqual(b[0].lines.map((l) => [l.region, l.form, l.isYours]),
    [['american', 'color', false], ['british', 'colour', true], ['canadian', 'colour', false], ['australian', 'colour', false]]);
  assert.deepEqual(b[1].lines.map((l) => l.region), ['american', 'british']);          // no AU/CA forms invented
  assert.ok(b.every((x) => !/mistake|wrong|incorrect/i.test(x.title)));
  assert.equal(regionalBlocks({ entries: [SPELLING] }, 'international')[0].lines.some((l) => l.isYours), false);
});

test('regional notes: absent, malformed or one-sided data shows nothing', () => {
  assert.deepEqual(regionalBlocks(null, 'american'), []);
  assert.deepEqual(regionalBlocks(undefined, 'american'), []);
  assert.deepEqual(regionalBlocks({ entries: [{ kind: 'spelling', forms: { american: 'x' }, note: null }] }, 'american'), []);
  assert.deepEqual(regionalBlocks({ entries: [{ kind: 'other', forms: { american: 'a', british: 'b' } }] }, 'american'), []);
  const w = src('app/word/[id].tsx');
  assert.match(w, /regionalBlocks\(d\?\.regional, prefs\.english_variant\)\.length \?/);
  assert.match(w, /testID="section-regional"/);
});

// ---- formatting fallbacks ----------------------------------------------------------------------

test('invalid or unsupported locales fall back without crashing', () => {
  const d = new Date(Date.UTC(2026, 11, 6, 12));
  assert.ok(formatLongDate(d, { locale: 'not a locale', timeZone: 'UTC' }).length > 0);
  assert.ok(formatShortDate(d, { locale: 'zz-ZZ', dateFormat: 'dmy', timeZone: 'UTC' }) === '06/12/2026');
  assert.equal(resolveLocale('sv', ['sv-SE']), 'en');
  assert.match(src('app/progress.tsx'), /toLocaleDateString\(locale,/);
});

// ---- release configuration -------------------------------------------------------------------

test('release APK builds have the startup diagnostic banner off; the stall panel stays', () => {
  const wf = src('../.github/workflows/android-apk.yml');
  assert.ok(!/echo "EXPO_PUBLIC_STARTUP_DIAGNOSTICS=1"/.test(wf));
  assert.ok(!/-diagnostic"/.test(wf));
  const verify = src('../.github/scripts/verify-apk.sh');
  assert.match(verify, /"Vocabist is taking too long to start"/);
  assert.match(src('src/startup/trace.ts'), /DIAGNOSTIC_BANNER: boolean = process\.env\.EXPO_PUBLIC_STARTUP_DIAGNOSTICS === '1'/);
});

test('the daily goal offers the same choices everywhere, and shows a legacy value that is set', async () => {
  const { DAILY_MINUTES, dailyMinuteOptions } = await import('../src/i18n/preferences.ts');
  assert.deepEqual([...DAILY_MINUTES], [5, 10, 15, 20]);
  assert.deepEqual(dailyMinuteOptions(10), [5, 10, 15, 20]);
  assert.deepEqual(dailyMinuteOptions(30), [5, 10, 15, 20, 30]);     // existing profiles that chose 30
  assert.deepEqual(dailyMinuteOptions(7), [5, 10, 15, 20]);          // never offer an unknown value
  assert.match(src('app/preferences.tsx'), /dailyMinuteOptions\(dailyMinutes\)\.map/);
  assert.match(src('app/settings/learning.tsx'), /dailyMinuteOptions\(minutes\)\.map/);   // moved from Profile (WP4)
  assert.match(src('src/components/onboarding/OnboardingStages.tsx'), /DAILY_MINUTES\.map/);   // both onboarding flows
  const backend = readFileSync(new URL('../../backend/preferences.py', import.meta.url), 'utf8');
  assert.match(backend, /DAILY_MINUTES = \(5, 10, 15, 20, 30\)/);   // the server accepts every value shown
});
