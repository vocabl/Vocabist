// Discover, Practice, Profile and Settings structure (WP4). Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { examAvailability, openableExams, sortedExams } from '../src/utils/exams.ts';
import { PREFERENCE_SECTIONS, preferenceSection, settingsDestinations } from '../src/utils/settings.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const exists = (p) => existsSync(new URL(`../${p}`, import.meta.url));
const order = (s, ids) => ids.map((id) => {
  const i = s.indexOf(id);
  assert.ok(i >= 0, `${id} missing`);
  return i;
});
const ascending = (xs) => xs.every((x, i) => i === 0 || xs[i - 1] < x);

test('1. the five tabs are Home | Discover | Raman | Practice | Profile', () => {
  const nav = src('src/navigation.ts');
  const names = [...nav.matchAll(/\{ name: '(\w+)', label: '(\w+)'/g)].map((m) => `${m[1]}:${m[2]}`);
  assert.deepEqual(names, ['home:Home', 'discover:Discover', 'raman:Raman', 'practice:Practice', 'profile:Profile']);
});

test('2. Discover, Practice and Progress use the one CEFR list', () => {
  for (const f of ['app/(tabs)/discover.tsx', 'app/(tabs)/practice.tsx', 'app/progress.tsx', 'app/settings/learning.tsx']) {
    const s = src(f);
    assert.match(s, /from '@\/src\/utils\/cefr'/, f);
    assert.ok(!/'A1', 'A2', 'B1', 'B2', 'C1', 'C2'/.test(s), `${f} has its own level list`);
    assert.ok(!/Upper intermediate/.test(s), `${f} has its own level names`);
  }
  for (const f of ['app/(tabs)/home.tsx', 'app/(tabs)/profile.tsx']) assert.ok(!/const LEVELS = /.test(src(f)), f);
});

test('3. exam availability is taken from the published word count and the plan', () => {
  const locked = ['gre', 'gmat'];
  assert.deepEqual(examAvailability({ slug: 'cefr', name: 'CEFR', word_count: 0 }, locked), { status: 'empty', label: 'No words published yet' });
  assert.deepEqual(examAvailability({ slug: 'gre', name: 'GRE', word_count: 120 }, locked), { status: 'pro', label: '120 words · part of Pro' });
  assert.deepEqual(examAvailability({ slug: 'ielts', name: 'IELTS', word_count: 1 }, locked), { status: 'available', label: '1 word' });
  assert.deepEqual(examAvailability({ slug: 'gre', name: 'GRE', word_count: 120 }, []), { status: 'available', label: '120 words' });
  assert.equal(examAvailability({ slug: 'x', name: 'X', word_count: 5 }, null).status, 'available');
  const exams = [
    { slug: 'cefr', name: 'CEFR', word_count: 0 },
    { slug: 'toefl', name: 'TOEFL', word_count: 80 },
    { slug: 'ielts', name: 'IELTS', word_count: 200 },
    { slug: 'sat', name: 'SAT', word_count: 50, active: true },
  ];
  assert.deepEqual(openableExams(exams).map((e) => e.slug), ['sat', 'ielts', 'toefl']);
  assert.deepEqual(sortedExams(exams).map((e) => e.slug), ['sat', 'ielts', 'toefl', 'cefr']);
  assert.deepEqual(openableExams(undefined), []);
});

test('4. an exam without words is listed but cannot be opened; Discover shows only openable exams', () => {
  const ex = src('app/exams.tsx');
  assert.match(ex, /sortedExams\(examsQ\.data\?\.exams\)/);
  assert.match(ex, /onPress=\{empty \? undefined : \(\) => router\.push\(`\/exam\/\$\{e\.slug\}`\)\}/);
  assert.match(ex, /testID=\{`exam-availability-\$\{e\.slug\}`\}>\{av\.label\}/);
  const d = src('app/(tabs)/discover.tsx');
  assert.match(d, /openableExams\(examsQ\.data\?\.exams\)/);
  assert.match(d, /subtitle=\{examAvailability\(e, lockedExams\)\.label\}/);
  assert.match(d, /testID: 'discover-all-exams'/);
  // search, levels, topics, exams, picked and recommended are all still there
  for (const id of ['search-input', 'level-grid', 'topic-grid', 'picked-words', 'recommended-words', 'discover-offline']) {
    assert.match(d, new RegExp(`testID="${id}"`), id);
  }
});

test('5. Practice has four groups in order, each with its activities', () => {
  const p = src('app/(tabs)/practice.tsx');
  const groups = order(p, ['testID="practice-group-daily"', 'testID="practice-group-skills"', 'testID="practice-group-structured"', 'testID="practice-group-tools"']);
  assert.ok(ascending(groups));
  assert.ok(ascending(order(p, ['<SectionHeader title="Daily learning"', '<SectionHeader title="Skills"', '<SectionHeader title="Structured learning"', '<SectionHeader title="Learning tools"'])));
  const inGroup = (ids, g) => ids.forEach((id) => {
    const i = p.indexOf(`testID="${id}"`);
    assert.ok(i > groups[g] && (g === 3 || i < groups[g + 1]), `${id} not in group ${g + 1}`);
  });
  inGroup(['mode-new', 'mode-review', 'mode-strengthen'], 0);
  inGroup(['mode-speaking', 'focus-listening', 'mode-scenarios'], 1);
  inGroup(['mode-paths', 'exams-card', 'mode-expressions'], 2);
  inGroup(['focus-saved', 'learn-anything-card', 'visual-capture-card', 'read-learn-card'], 3);
  assert.ok(ascending(order(p, ['title="Learn new words"', 'title="Smart Review"', 'title="Strengthen weak words"'])));
});

test('6. speaking is not advertised as assessed when assessment is off', () => {
  const p = src('app/(tabs)/practice.tsx');
  assert.match(p, /const speakingScored = !useCapabilities\(\)\.unavailable\('speaking_assessment'\);/);
  assert.match(p, /title=\{speakingScored \? 'Speaking practice' : 'Listen & Repeat'\}/);
  assert.match(p, /: 'Hear a word, say it aloud\. No scoring yet\.'/);
  assert.match(src('app/speaking/index.tsx'), /title=\{status\?\.available \? 'Speaking practice' : 'Listen & Repeat'\}/);
});

test('7. Practice keeps the texts the emulator driver uses and drops duplicate entries', () => {
  const p = src('app/(tabs)/practice.tsx');
  assert.match(p, /title="Learn new words"/);
  assert.match(p, /title="Learn from your text"/);
  assert.ok(!/focus-slipping/.test(p), 'duplicate of Smart Review');
  assert.ok(!/focus-related/.test(p), 'only pointed at Discover');
  const driver = src('../.github/scripts/ui_e2e.py');
  assert.match(driver, /wait_for\("Learn new words"/);
  assert.match(driver, /scroll_to\("Learn from your text"/);
});

test('8. Settings has the eight destinations, honest about what is not available', () => {
  const d = settingsDestinations({ planLine: 'Vocabist Free', supportEmail: null });
  assert.deepEqual(d.map((x) => x.title), ['Learning preferences', 'Exam preferences', 'Language & region', 'Appearance', 'Notifications',
    'Account & security', 'Subscription', 'Support & legal']);
  assert.deepEqual(d.map((x) => x.href), ['/settings/learning', '/exams', '/preferences?section=region', '/preferences?section=appearance',
    '/preferences?section=notifications', '/settings/account', '/paywall', '/settings/support']);
  assert.equal(d.find((x) => x.id === 'exam').subtitle, 'Choose the test you are preparing for');
  assert.equal(settingsDestinations({ planLine: 'Free', examLine: 'IELTS' }).find((x) => x.id === 'exam').subtitle, 'IELTS');
  assert.equal(d.find((x) => x.id === 'appearance').subtitle, 'System');           // the default choice
  assert.equal(settingsDestinations({ planLine: 'Free', appearanceLine: 'Dark' }).find((x) => x.id === 'appearance').subtitle, 'Dark');
  assert.equal(d.find((x) => x.id === 'notifications').subtitle, "Reminders aren't available yet");
  assert.equal(d.find((x) => x.id === 'subscription').subtitle, 'Vocabist Free');
  assert.equal(d.find((x) => x.id === 'support').subtitle, 'Privacy policy and terms');
  assert.equal(settingsDestinations({ planLine: 'x', supportEmail: 'help@example.org' }).find((x) => x.id === 'support').subtitle,
    'Privacy policy, terms and contact');
  assert.equal(new Set(d.map((x) => x.testID)).size, 8);
});

test('9. a preferences section opens on its own; without one every preference is shown', () => {
  assert.deepEqual([...PREFERENCE_SECTIONS], ['region', 'appearance', 'notifications']);
  assert.equal(preferenceSection('region'), 'region');
  assert.equal(preferenceSection(['notifications']), 'notifications');
  assert.equal(preferenceSection('learning'), null);
  assert.equal(preferenceSection(undefined), null);
  const p = src('app/preferences.tsx');
  assert.match(p, /const section = setupMode \? null : preferenceSection\(sectionParam\);/);
  assert.match(p, /\{!section \|\| section === 'region' \? regional : null\}/);
  assert.match(p, /\{section === 'appearance' \? appearance : section === 'notifications' \? notifications : null\}/);
  // the full screen still has every control the old links and the driver use
  for (const id of ['pref-country', 'pref-appearance', 'pref-notifications', 'pref-timezone']) assert.match(p, new RegExp(`testID="${id}"`));
  assert.match(p, /testID=\{`pref-time-\$\{f\}`\}/);
  // reminders stay off and disabled
  assert.match(p, /value=\{false\} disabled/);
});

test('10. Profile is an overview: identity, level, streak, words learned, today, plan', () => {
  const p = src('app/(tabs)/profile.tsx');
  for (const id of ['profile-identity', 'profile-level', 'profile-streak', 'profile-words-learned', 'profile-today', 'profile-plan', 'profile-progress', 'profile-settings', 'profile-library', 'profile-saved-words']) {
    assert.match(p, new RegExp(`testID="${id}"`), id);
  }
  assert.match(p, /s\.totals\.streak/);
  assert.match(p, /s\.totals\.words_learned/);
  assert.match(p, /settingsDestinations\(\{ planLine: planName, supportEmail: legal\.supportEmail, appearanceLine: appearanceLabel\(prefs\.appearance\), examLine: prof\?\.exam_slug \? prof\.exam_slug\.toUpperCase\(\) : undefined \}\)/);
  // no settings controls on the overview: each lives in its destination
  for (const re of [/<Chip/, /<TextInput/, /dailyMinuteOptions/, /setPreferredAccent/, /\/auth\/password/, /method: 'PATCH'/]) {
    assert.ok(!re.test(p), `Profile still has ${re}`);
  }
});

test('11. every setting lives in one destination, with nothing invented', () => {
  const l = src('app/settings/learning.tsx');
  for (const id of ['pref-level', 'profile-goal', 'pref-goals', 'pref-exam', 'pref-language', 'pref-accent']) assert.match(l, new RegExp(`testID="${id}"`), id);
  assert.match(l, /save\('level', \{ level: l \}/);
  assert.match(l, /save\('minutes', \{ daily_minutes: m \}/);
  const a = src('app/settings/account.tsx');
  for (const id of ['name-edit', 'password-toggle', 'delete-account-link', 'logout-button']) assert.match(a, new RegExp(`testID="${id}"`), id);
  assert.match(a, /api\('\/auth\/password', \{ method: 'POST', body: \{ current_password: pwCur, new_password: pwNew \} \}\)/);
  const s = src('app/settings/support.tsx');
  assert.match(s, /\{legal\.supportEmail \? \(/);
  for (const f of ['app/settings/support.tsx', 'app/settings/account.tsx', 'app/settings/learning.tsx', 'app/(tabs)/profile.tsx']) {
    assert.doesNotMatch(src(f), /Not provided yet|NOT_PROVIDED|\$\d+\.\d\d/, f);
  }
  // the accent stays separate from the English variety (only US/UK audio exists); the note says where it is
  assert.match(src('src/i18n/messages/en.ts'), /Profile → Learning preferences → Pronunciation audio/);
});

test('12. routes, deep links, back and scroll reset are kept', () => {
  for (const f of ['app/preferences.tsx', 'app/paywall.tsx', 'app/legal/privacy.tsx', 'app/legal/terms.tsx', 'app/account-delete.tsx',
    'app/exams.tsx', 'app/settings/learning.tsx', 'app/settings/account.tsx', 'app/settings/support.tsx']) assert.ok(exists(f), f);
  const layout = src('app/_layout.tsx');
  for (const r of ['preferences', 'settings/learning', 'settings/account', 'settings/support']) {
    assert.match(layout, new RegExp(`<Stack\\.Screen name="${r}" options=\\{\\{ animation: 'slide_from_right' \\}\\} />`), r);
  }
  const back = src('src/components/BackHeader.tsx');
  assert.match(back, /router\.canGoBack\(\) \? router\.back\(\) : router\.replace\(fallback as Href\)/);
  assert.match(back, /fallback = '\/\(tabs\)\/profile'/);
  // the new screens scroll through the shared Screen (scroll reset, src/components/Scrollable.tsx)
  for (const f of ['app/settings/learning.tsx', 'app/settings/account.tsx', 'app/settings/support.tsx']) {
    assert.match(src(f), /<Screen testID=/, f);
    assert.match(src(f), /<BackHeader /, f);
  }
  assert.match(src('app/(tabs)/discover.tsx'), /BackHandler\.addEventListener\('hardwareBackPress'/);
  assert.match(src('app/preferences.tsx'), /router\.canGoBack\(\) \? router\.back\(\) : router\.replace\(tabHref\('profile'\)\)/);
});
