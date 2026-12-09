// Internationalisation, countries, time zones, preferences and onboarding wiring. Plain Node (full ICU).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  coverage, firstDayOfWeek, formatClockTime, formatCurrency, formatLongDate, formatNumber, formatShortDate, formatTime,
  INTERFACE_LOCALES, pluralCategory, resolveLocale, translate,
} from '../src/i18n/core.ts';
// messages/index.ts uses extensionless imports (Metro); load the files directly here.
import en from '../src/i18n/messages/en.ts';
import es from '../src/i18n/messages/es.ts';
import fr from '../src/i18n/messages/fr.ts';
import de from '../src/i18n/messages/de.ts';
import pt from '../src/i18n/messages/pt.ts';
import it from '../src/i18n/messages/it.ts';
import nl from '../src/i18n/messages/nl.ts';
import pl from '../src/i18n/messages/pl.ts';
import hi from '../src/i18n/messages/hi.ts';
import {
  COUNTRY_CODES, countryName, flagEmoji, isCountryCode, popularCountries, POPULAR_CODES, searchCountries,
  sortedCountries, suggestedCountry,
} from '../src/i18n/countries.ts';
import { allTimeZones, deviceTimeZone, engineKnowsZone, offsetLabel, searchTimeZones, zoneCity, zoneLabel } from '../src/i18n/timezones.ts';
import { defaultPreferences, draftToOnboardingBody, mergePreferences, newDraft, usableDraft } from '../src/i18n/preferences.ts';

const DICTIONARIES = { en, es, fr, de, pt, it, nl, pl, hi };

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const EN = DICTIONARIES.en;

// ---- locale resolution and translation ------------------------------------------------

test('locale resolution: choice, then device, then English', () => {
  assert.equal(resolveLocale('de', ['fr-FR']), 'de');
  assert.equal(resolveLocale(null, ['pt-BR']), 'pt');
  assert.equal(resolveLocale(undefined, ['sv-SE', 'nl-NL']), 'nl');
  assert.equal(resolveLocale('xx', ['ja-JP']), 'en');
});

test('translation, parameters and English fallback', () => {
  assert.equal(translate(DICTIONARIES, 'es', 'welcome.getStarted'), 'Empezar');
  assert.equal(translate(DICTIONARIES, 'fr', 'common.stepOf', { current: 2, total: 7 }), 'Étape 2 sur 7');
  assert.equal(translate(DICTIONARIES, 'pt', 'prefs.title'), 'Preferences');           // pt is partial -> English
  assert.equal(translate(DICTIONARIES, 'de', 'no.such.key'), 'no.such.key');
  assert.equal(translate(DICTIONARIES, 'en', 'prefs.timezoneCurrent', { zone: 'Europe/Paris' }), 'Learning day follows Europe/Paris');
});

test('plurals follow each language', () => {
  assert.equal(translate(DICTIONARIES, 'en', 'daily.minutes', { count: 1 }), '1 minute');
  assert.equal(translate(DICTIONARIES, 'en', 'daily.minutes', { count: 10 }), '10 minutes');
  assert.equal(translate(DICTIONARIES, 'pl', 'daily.minutes', { count: 1 }), '1 minuta');
  assert.equal(translate(DICTIONARIES, 'pl', 'daily.minutes', { count: 3 }), '3 minuty');
  assert.equal(translate(DICTIONARIES, 'pl', 'daily.minutes', { count: 5 }), '5 minut');
  assert.equal(translate(DICTIONARIES, 'pl', 'daily.minutes', { count: 22 }), '22 minuty');
  assert.equal(translate(DICTIONARIES, 'fr', 'daily.minutes', { count: 0 }), '0 minute');
  assert.equal(pluralCategory('en', 1), 'one');
});

test('the app dictionary index lists every interface language', () => {
  const idx = src('src/i18n/messages/index.ts');
  for (const l of INTERFACE_LOCALES) assert.match(idx, new RegExp(`import ${l.code} from './${l.code}';`));
  assert.match(idx, /DICTIONARIES: Dictionaries = \{ en, es, fr, de, pt, it, nl, pl, hi \}/);
});

test('coverage is honest: en/es/fr/de complete, the rest partial but covering onboarding', () => {
  for (const l of ['en', 'es', 'fr', 'de']) assert.equal(coverage(DICTIONARIES, l), 1, l);
  const onboardingKeys = Object.keys(EN).filter((k) => /^(common|welcome|country|language|english|goals?|daily|notify|summary)\./.test(k));
  for (const l of ['pt', 'it', 'nl', 'pl', 'hi']) {
    const c = coverage(DICTIONARIES, l);
    assert.ok(c > 0.4 && c < 1, `${l}: ${c}`);
    for (const k of onboardingKeys) assert.ok(DICTIONARIES[l][k] !== undefined, `${l} misses ${k}`);
  }
  assert.deepEqual(INTERFACE_LOCALES.map((l) => l.code), ['en', 'es', 'fr', 'de', 'pt', 'it', 'nl', 'pl', 'hi']);
});

test('every translation keeps the placeholders of the English string', () => {
  const ph = (v) => (typeof v === 'string' ? [v] : Object.values(v)).flatMap((s) => s.match(/\{\w+\}/g) ?? []).sort();
  for (const [loc, dict] of Object.entries(DICTIONARIES)) {
    for (const [k, v] of Object.entries(dict)) {
      assert.ok(k in EN, `${loc}: unknown key ${k}`);
      assert.deepEqual([...new Set(ph(v))], [...new Set(ph(EN[k]))], `${loc}:${k}`);
    }
  }
});

test('long translations stay within layout limits (wrapping text, no truncation)', () => {
  for (const [loc, dict] of Object.entries(DICTIONARIES)) {
    for (const [k, v] of Object.entries(dict)) {
      for (const s of typeof v === 'string' ? [v] : Object.values(v)) assert.ok(s.length <= 200, `${loc}:${k} is ${s.length} chars`);
    }
  }
  // Option and summary text in onboarding wraps (flex: 1, no single-line truncation).
  const g = src('src/components/onboarding/OnboardingStages.tsx');
  assert.ok(!/numberOfLines=\{1\}/.test(g));
  assert.ok(!/numberOfLines=\{1\}/.test(src('app/(auth)/get-started.tsx')));
  assert.match(g, /<View style=\{\{ flex: 1 \}\}>\s*<AppText variant="bodyStrong">\{title\}<\/AppText>/);
});

// ---- formatting ---------------------------------------------------------------------

const AT = new Date(Date.UTC(2026, 6, 4, 19, 5));     // 4 July 2026 19:05 UTC

test('time: user choice of 12-hour or 24-hour, otherwise the locale decides', () => {
  assert.match(formatTime(AT, { locale: 'en-US', timeFormat: 'auto', timeZone: 'UTC' }), /^7:05\s?PM$/);
  assert.equal(formatTime(AT, { locale: 'de', timeFormat: 'auto', timeZone: 'UTC' }), '19:05');
  assert.equal(formatTime(AT, { locale: 'en-US', timeFormat: '24h', timeZone: 'UTC' }), '19:05');
  assert.match(formatTime(AT, { locale: 'de', timeFormat: '12h', timeZone: 'UTC' }), /7:05\s?PM/i);
  assert.match(formatClockTime('07:30', { locale: 'en-US', timeFormat: '12h' }), /^7:30\s?AM$/);
  assert.equal(formatClockTime('07:30', { locale: 'fr', timeFormat: '24h' }), '07:30');
});

test('time zone: the same instant shows each user their own local time', () => {
  assert.equal(formatTime(AT, { locale: 'en-GB', timeFormat: '24h', timeZone: 'Europe/London' }), '20:05');   // BST
  assert.equal(formatTime(AT, { locale: 'en-GB', timeFormat: '24h', timeZone: 'Asia/Kolkata' }), '00:35');
  assert.equal(formatTime(AT, { locale: 'en-GB', timeFormat: '24h', timeZone: 'Not/AZone' }).length > 0, true);
});

test('dates: localised long form and the chosen numeric format', () => {
  assert.equal(formatLongDate(AT, { locale: 'fr', timeZone: 'UTC' }), 'samedi 4 juillet');
  assert.equal(formatLongDate(AT, { locale: 'de', timeZone: 'UTC' }), 'Samstag, 4. Juli');
  assert.equal(formatLongDate(AT, { locale: 'en-US', timeZone: 'UTC' }), 'Saturday, July 4');
  assert.equal(formatShortDate(AT, { locale: 'en', dateFormat: 'dmy', timeZone: 'UTC' }), '04/07/2026');
  assert.equal(formatShortDate(AT, { locale: 'en', dateFormat: 'mdy', timeZone: 'UTC' }), '07/04/2026');
  assert.equal(formatShortDate(AT, { locale: 'en', dateFormat: 'ymd', timeZone: 'UTC' }), '2026-07-04');
  assert.equal(formatShortDate(AT, { locale: 'de', dateFormat: 'auto', timeZone: 'UTC' }), '04.07.2026');
  // 23:30 UTC on 4 July is already 5 July in Sydney.
  const late = new Date(Date.UTC(2026, 6, 4, 23, 30));
  assert.equal(formatShortDate(late, { locale: 'en', dateFormat: 'ymd', timeZone: 'Australia/Sydney' }), '2026-07-05');
});

test('numbers and currency use the locale; currency always comes from an ISO code', () => {
  assert.equal(formatNumber(1234.5, 'de'), '1.234,5');
  assert.equal(formatNumber(1234.5, 'en-US'), '1,234.5');
  assert.equal(formatNumber(1234.5, 'fr').replace(/\s/g, ' '), '1 234,5');
  assert.equal(formatCurrency(7.99, 'USD', 'en-US'), '$7.99');
  assert.equal(formatCurrency(7.99, 'GBP', 'en-GB'), '£7.99');
  assert.equal(formatCurrency(7.99, 'EUR', 'de').replace(/\s/g, ' '), '7,99 €');
  assert.equal(formatCurrency(7.99, 'X', 'en'), '7.99 X');          // invalid ISO code: plain fallback
});

test('week start: explicit choice wins; automatic falls back to Monday', () => {
  assert.equal(firstDayOfWeek('sunday', 'GB', 'en'), 0);
  assert.equal(firstDayOfWeek('monday', 'US', 'en'), 1);
  assert.equal(firstDayOfWeek('saturday', null, 'en'), 6);
  assert.ok([0, 1, 6].includes(firstDayOfWeek('auto', 'US', 'en')));
});

// ---- countries -----------------------------------------------------------------------

test('all 249 ISO 3166-1 countries and territories plus Kosovo, unique and alphabetical', () => {
  assert.equal(COUNTRY_CODES.length, 250);
  assert.equal(new Set(COUNTRY_CODES).size, 250);
  for (const c of ['US', 'GB', 'IE', 'DE', 'FR', 'NL', 'ES', 'IT', 'SE', 'NO', 'DK', 'FI', 'CH', 'AT', 'BE', 'PT', 'PL',
    'CA', 'AU', 'NZ', 'IN', 'SG', 'AE', 'XK']) assert.ok(isCountryCode(c), c);
  const names = sortedCountries('en').map((c) => c.name);
  const collator = new Intl.Collator('en', { sensitivity: 'base' });
  assert.deepEqual(names, [...names].sort(collator.compare));
});

test('popular countries come first in the agreed order, not India first', () => {
  assert.deepEqual(popularCountries().slice(0, 3).map((c) => c.code), ['US', 'GB', 'CA']);
  assert.ok(POPULAR_CODES.indexOf('IN') > POPULAR_CODES.indexOf('FI'));
});

test('country search: by name, localised name, accents ignored, or ISO code', () => {
  assert.equal(searchCountries('germ')[0].code, 'DE');
  assert.equal(searchCountries('de')[0].code, 'DE');                 // exact code first
  assert.equal(searchCountries('gb')[0].code, 'GB');
  assert.equal(searchCountries('aland')[0].code, 'AX');
  assert.equal(searchCountries('cote')[0].code, 'CI');
  assert.equal(searchCountries('kingdom')[0].code, 'GB');
  assert.equal(searchCountries('deutschland', 'de')[0].code, 'DE');   // localised name
  assert.equal(searchCountries('germany', 'de')[0].code, 'DE');       // English still works
  assert.equal(countryName('DE', 'fr'), 'Allemagne');
  assert.equal(searchCountries('zzzz').length, 0);
  assert.equal(searchCountries('').length, 250);
});

test('flags are generated from the code; device region is only a suggestion', () => {
  assert.equal(flagEmoji('gb'), '🇬🇧');
  assert.equal(flagEmoji('US'), '🇺🇸');
  assert.equal(flagEmoji('1'), '');
  assert.equal(suggestedCountry(['en-GB']), 'GB');
  assert.equal(suggestedCountry(['fr']), null);
});

// ---- time zones -----------------------------------------------------------------------

const REQUIRED = ['America/New_York', 'America/Los_Angeles', 'Europe/London', 'Europe/Paris', 'Europe/Berlin',
  'Asia/Kolkata', 'Asia/Singapore', 'Australia/Sydney'];

test('time zones come from the engine tz database and include every required zone', () => {
  const zones = allTimeZones();
  assert.ok(zones.length > 300);
  for (const z of REQUIRED) {
    assert.ok(zones.includes(z) || engineKnowsZone(z), z);
  }
  assert.ok(typeof deviceTimeZone() === 'string');
  assert.ok(!engineKnowsZone('Mars/Olympus') && !engineKnowsZone('../x'));
});

test('offsets are computed live, so DST is right on both sides of a change', () => {
  const jan = new Date(Date.UTC(2026, 0, 15, 12));
  const jul = new Date(Date.UTC(2026, 6, 15, 12));
  assert.equal(offsetLabel('America/New_York', jan), 'GMT-5');
  assert.equal(offsetLabel('America/New_York', jul), 'GMT-4');
  assert.equal(offsetLabel('America/Los_Angeles', jul), 'GMT-7');
  assert.equal(offsetLabel('Europe/London', jan), 'GMT');
  assert.equal(offsetLabel('Europe/London', jul), 'GMT+1');
  assert.equal(offsetLabel('Europe/Paris', jul), 'GMT+2');
  assert.equal(offsetLabel('Europe/Berlin', jan), 'GMT+1');
  assert.equal(offsetLabel('Asia/Kolkata', jul), 'GMT+5:30');
  assert.equal(offsetLabel('Asia/Singapore', jan), 'GMT+8');
  assert.equal(offsetLabel('Australia/Sydney', jan), 'GMT+11');   // southern summer
  assert.equal(offsetLabel('Australia/Sydney', jul), 'GMT+10');
  assert.equal(zoneLabel('Asia/Kolkata', jul), 'Kolkata (GMT+5:30)');
});

test('time-zone search by city', () => {
  assert.equal(searchTimeZones('new york')[0], 'America/New_York');
  assert.equal(searchTimeZones('los ang')[0], 'America/Los_Angeles');
  assert.ok(searchTimeZones('berlin').includes('Europe/Berlin'));
  assert.equal(zoneCity('America/Argentina/Buenos_Aires'), 'Buenos Aires');
});

// ---- preferences and onboarding draft ------------------------------------------------------

test('defaults are international and independent of country', () => {
  const d = defaultPreferences();
  assert.equal(d.english_variant, 'international');
  assert.equal(d.interface_locale, 'en');
  assert.equal(d.timezone_mode, 'device');
  const p = mergePreferences(d, { country_code: 'GB' });
  assert.equal(p.english_variant, 'international');
  assert.equal(mergePreferences({ english_variant: 'american' }, { country_code: 'GB' }).english_variant, 'american');
  assert.equal(mergePreferences(null, { notifications: { daily_reminder: true } }).notifications.reminder_time, '19:00');
});

test('onboarding draft: defaults, skipped country, and the body sent after sign-up', () => {
  const d = newDraft('fr', 'Europe/Paris');
  assert.equal(d.daily_minutes, 10);
  assert.equal(d.english_variant, 'international');
  assert.equal(d.country_code, null);                         // country is optional (Skip)
  const body = draftToOnboardingBody({ ...d, learning_goals: ['proficiency_test', 'career'], completed_at: Date.now() });
  assert.equal(body.reason, 'English test');
  assert.equal(body.level, 'B1');
  assert.equal(body.daily_minutes, 10);
  assert.equal(body.preferences.interface_locale, 'fr');
  assert.equal(body.preferences.timezone, 'Europe/Paris');
  assert.equal(body.preferences.regional_confirmed, true);
  assert.ok(!('country_code' in body.preferences));           // skipped: not sent
  const withCountry = draftToOnboardingBody({ ...d, country_code: 'NL', completed_at: Date.now() });
  assert.equal(withCountry.preferences.country_code, 'NL');
  assert.equal(withCountry.reason, 'Everyday English');
  assert.equal(usableDraft({ ...d, completed_at: Date.now() }), true);
  assert.equal(usableDraft(d), false);                         // unfinished
  assert.equal(usableDraft({ ...d, completed_at: Date.now() - 8 * 86400000 }), false);
});

test('every reason the app sends is accepted by the profile API', () => {
  const choices = src('../backend/server.py').match(/REASON_CHOICES = \(([\s\S]*?)\)/)[1];
  for (const g of ['everyday', 'speaking', 'professional', 'study_abroad', 'academic', 'reading', 'writing', 'proficiency_test', 'career']) {
    const r = draftToOnboardingBody({ ...newDraft(), learning_goals: [g], completed_at: Date.now() }).reason;
    assert.ok(choices.includes(`"${r}"`), `${g} -> ${r}`);
  }
});

// ---- screen wiring ------------------------------------------------------------------------

test('first launch: welcome -> onboarding before sign-up; returning users go to log in', () => {
  const w = src('app/(auth)/welcome.tsx');
  assert.match(w, /router\.push\('\/\(auth\)\/get-started' as Href\)/);
  assert.match(w, /t\('welcome\.title'\)/);
  assert.match(w, /t\('welcome\.haveAccount'\)/);
  const g = src('app/(auth)/get-started.tsx');
  // Phase 7.2: no reminders step until reminders exist
  // Phase 2: three stages, shared by both onboarding entry points
  assert.match(g, /const STEPS = ONBOARDING_STAGES;/);
  assert.match(src('src/i18n/preferences.ts'), /export const ONBOARDING_STAGES = \['english', 'goals', 'routine'\] as const;/);
  assert.doesNotMatch(g, /<Switch/);
  assert.match(g, /router\.push\('\/\(auth\)\/register' as Href\)/);
  assert.match(src('app/(auth)/_layout.tsx'), /name="get-started"/);
});

test('country choice never changes language or English variant in onboarding', () => {
  const g = src('src/components/onboarding/OnboardingStages.tsx');
  const found = [...g.matchAll(/onChange\(\{ country_code: [^}]*\}\)/g)];
  assert.equal(found.length, 2);
  for (const m of found) {
    assert.ok(!/interface_locale|english_variant/.test(m[0]), m[0]);
  }
});

test('after sign-up the draft is applied once, without asking again', () => {
  const o = src('app/onboarding.tsx');
  assert.match(o, /usableDraft\(draft\)/);
  assert.match(o, /api\('\/onboarding', \{ method: 'POST', body: draftToOnboardingBody\(draft\) \}\)/);
  assert.match(o, /storage\.removeItem\(DRAFT_KEY\)/);
});

test('preferences: provider wraps the app without blocking startup; settings and setup screens exist', () => {
  const l = src('app/_layout.tsx');
  assert.ok(l.indexOf('<AuthProvider>') < l.indexOf('<PreferencesProvider>'));
  assert.ok(l.indexOf('<PreferencesProvider>') < l.indexOf('<RootNav fontsReady'));
  const p = src('app/preferences.tsx');
  for (const id of ['pref-country', 'pref-explanation', 'pref-timezone', 'pref-timezone-device', 'setup-confirm']) {
    assert.match(p, new RegExp(`testID="${id}"`));
  }
  // Profile lists the Settings destinations; "Language & region" opens these preferences
  assert.match(src('src/utils/settings.ts'), /href: '\/preferences\?section=region', icon: 'earth', testID: 'profile-preferences'/);
  assert.match(src('app/(tabs)/profile.tsx'), /settingsDestinations\(/);
  assert.match(src('app/(tabs)/home.tsx'), /testID="regional-setup-card"/);
});

test('no India-specific default labels remain in onboarding or profile', () => {
  for (const f of ['app/onboarding.tsx', 'app/(tabs)/profile.tsx', 'app/(auth)/get-started.tsx', 'src/i18n/messages/en.ts']) {
    assert.ok(!/Competitive exams|₹|rupee/i.test(src(f)), f);
  }
});
