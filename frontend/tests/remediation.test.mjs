// Regression tests for the Dec 2026 Vocabist product excellence remediation.
// Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  buildReminderPlan,
  nativeRemindersAvailable,
  parseReminderTime,
  REMINDER_CHANNELS,
} from '../src/utils/reminders.ts';
import { LOOKUP_TIMEOUT_MS, viewFromResult } from '../src/utils/wordLookup.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('1. reminder planner parses times safely, deduplicates, uses timezone, and excludes disabled kinds', () => {
  assert.deepEqual(parseReminderTime('08:30'), { hour: 8, minute: 30 });
  assert.deepEqual(parseReminderTime('bad'), { hour: 19, minute: 0 });
  assert.deepEqual(parseReminderTime('25:99'), { hour: 19, minute: 0 });

  assert.equal(nativeRemindersAvailable(), false);
  assert.equal(REMINDER_CHANNELS.length, 3);

  const none = buildReminderPlan({
    daily_reminder: false,
    review_reminder: false,
    streak_reminder: false,
    reminder_time: '09:00',
    timeZone: 'Asia/Kolkata',
  });
  assert.deepEqual(none, []);

  const plan = buildReminderPlan({
    daily_reminder: true,
    review_reminder: true,
    streak_reminder: true,
    reminder_time: '09:15',
    timeZone: 'Asia/Kolkata',
  });
  assert.equal(plan.length, 3);
  assert.equal(new Set(plan.map((p) => p.id)).size, 3);
  assert.ok(plan.every((p) => p.timeZone === 'Asia/Kolkata'));
  assert.equal(plan[0].deepLink, '/plan');
  assert.equal(plan[1].deepLink, '/review');
  assert.equal(plan[2].deepLink, '/(tabs)/home');
});

test('2. word lookup distinguishes upstream unavailable from genuinely not found', () => {
  assert.equal(LOOKUP_TIMEOUT_MS, 12000);
  const unavailable = viewFromResult('navigate', { in_bank: false, found: false, headword: 'navigate', simple_definition: null, lookup_status: 'unavailable' });
  assert.equal(unavailable.kind, 'error');
  assert.match(unavailable.message, /try again/i);

  const missing = viewFromResult('zxqv', { in_bank: false, found: false, headword: 'zxqv', simple_definition: null, lookup_status: 'not_found' });
  assert.equal(missing.kind, 'not_found');
});

test('3. social API client never double-stringifies JSON bodies', () => {
  const s = src('src/api/social.ts');
  assert.doesNotMatch(s, /body:\s*JSON\.stringify\(/);
  assert.match(s, /listComments:/);
  assert.match(s, /markNotificationRead:/);
  assert.match(s, /createSharedCollection:/);
  assert.match(s, /createChallenge:/);
});

test('4. audio pipeline includes monotonic overlap guard, prefetch, negative TTL and latency metric', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /let playSeq = 0;/);
  assert.match(a, /NEGATIVE_META_TTL_MS/);
  assert.match(a, /export function getLastAudioMetric/);
  assert.match(a, /export async function prefetchWordAudio/);
  const pc = src('src/components/word/PronunciationControls.tsx');
  assert.match(pc, /prefetchWordAudio\(wordId\)/);
  assert.match(pc, /activeKey/);
});

test('5. admin hook is keyed by user_id and exposes refetch for Profile pull-to-refresh', () => {
  const admin = src('src/api/admin.ts');
  assert.match(admin, /queryKey: \['admin-me', user\?\.user_id \?\? null\]/);
  assert.match(admin, /enabled: Boolean\(user\?\.user_id\)/);
  assert.match(admin, /refetch: q\.refetch/);
  // useAuth import must sit at the top with the other imports.
  assert.ok(admin.indexOf("import { useAuth }") < 500);
  const profile = src('app/(tabs)/profile.tsx');
  assert.match(profile, /refetchAdmin/);
});

test('6. Home removes prominent date heading and uses full-width FeaturedReadingCard', () => {
  const home = src('app/(tabs)/home.tsx');
  assert.doesNotMatch(home, /todayLabel\(\)/);
  assert.match(home, /<FeaturedReadingCard/);
  assert.match(home, /sideBySide=\{hasReviewsDue && !\(!rec && reading\)\}/);
  // WordSpotlight appears before DailyGoalCard in Home.
  assert.ok(home.indexOf('<WordSpotlight') < home.indexOf('<DailyGoalCard'));
});

test('7. Word Detail replaces raw developer labels and measures sticky bar overlap cleanly', () => {
  const wd = src('app/word/[id].tsx');
  assert.match(wd, /friendlyProvenance\(d\.word_dna\.provenance\.source\)/);
  assert.match(wd, /guideQualityLabel\(d\.word_dna\.completeness\.score\)/);
  assert.doesNotMatch(wd, /FSRS-6 review status:/);
  assert.doesNotMatch(wd, /pending verified source/);
  assert.doesNotMatch(wd, /evidence_level\} evidence/);
  assert.match(wd, /setScrollViewportH/);
  assert.match(wd, /setStickyH/);
});

test('8. Reading screen softens modal scrim and does not cache unavailable lookups', () => {
  const read = src('app/read/[id].tsx');
  assert.match(read, /lookup_status !== 'unavailable'/);
  assert.match(read, /rgba\(11,37,69,0\.16\)/);
});

test('9. Library Collections and Tags tabs show Skeleton while loading', () => {
  const saved = src('app/(tabs)/saved.tsx');
  assert.match(saved, /colsQ\.isLoading \? \(/);
  assert.match(saved, /tagsQ\.isLoading \? \(/);
  assert.match(saved, /wordsQ\.isError \? \(/);
  assert.match(saved, /discoverQ\.isError \? \(/);
});

test('10. interactive Raman mascot exists with all 7 states and integrates into Home, Raman, and sessions', () => {
  const mascot = src('src/components/raman/RamanMascot.tsx');
  for (const st of ['idle', 'greeting', 'thinking', 'explaining', 'correct', 'incorrect', 'achievement']) {
    assert.match(mascot, new RegExp(`'${st}'`), st);
  }
  assert.match(mascot, /useReducedMotion\(\)/);
  assert.match(mascot, /scheme === 'dark'/);
  assert.match(mascot, /onPress\?: \(\) => void/);

  assert.match(src('app/(tabs)/home.tsx'), /<RamanMascot/);
  assert.match(src('app/raman.tsx'), /<RamanMascot/);
  assert.match(src('app/raman.tsx'), /testID="raman-thinking-mascot"/);
  assert.match(src('src/components/practice/AnswerFeedback.tsx'), /<RamanMascot/);
  assert.match(src('src/components/practice/SessionSummary.tsx'), /<RamanMascot/);
});

test('11. async state bugs fixed across Admin, Review, Raman history, Reading, Profile, and Community', () => {
  const adminIdx = src('app/admin/index.tsx');
  assert.match(adminIdx, /q\.isError \|\| !d/);
  const adminLayout = src('app/admin/_layout.tsx');
  assert.match(adminLayout, /admin-guard-error/);
  assert.match(src('src/api/admin.ts'), /isError: Boolean\(user\?\.user_id\) && q\.isError/);

  assert.match(src('app/review.tsx'), /slippingQ\.isError/);
  assert.match(src('app/raman.tsx'), /convsQ\.isLoading/);
  assert.match(src('app/raman.tsx'), /convsQ\.isError/);
  assert.match(src('app/read/[id].tsx'), /<Reader key=\{String\(id\)\}/);
  assert.match(src('app/(tabs)/profile.tsx'), /profQ\.isError/);

  const social = src('app/social/index.tsx');
  assert.match(social, /onRefresh=\{onRefreshActive\}/);
  assert.match(social, /boardQ\.isError/);
  assert.match(social, /useState<'public' \| 'friends'>\('public'\)/);
  assert.doesNotMatch(social, /colVisibility.*'followers'/);
  assert.match(social, /setUsernameDraft\(null\)/);
});

test('12. local reminder scheduler reconciler handles disabled, denied, and granted flows safely', () => {
  const sched = src('src/utils/reminderScheduler.ts');
  assert.match(sched, /disabled_all/);
  assert.match(sched, /permission_denied/);
  assert.match(sched, /ensureAndroidChannels/);
  assert.match(sched, /VOCABIST_REMINDER_PREFIX/);
  assert.doesNotMatch(sched, /expo-notifications['"]/);
});

test('13. search debounce, AbortSignal cancellation, per-row Community busy states, and session cancel UI', () => {
  const deb = src('src/hooks/useDebouncedValue.ts');
  assert.match(deb, /export function useDebouncedValue/);
  assert.match(deb, /clearTimeout\(id\)/);

  const adminApi = src('src/api/admin.ts');
  assert.match(adminApi, /reviewQueue:.*signal\?: AbortSignal/);
  assert.match(adminApi, /contentV2:.*signal\?: AbortSignal/);
  const socialApi = src('src/api/social.ts');
  assert.match(socialApi, /discover: \(q = '', signal\?: AbortSignal\)/);
  assert.match(socialApi, /\/social\/discover\?q=\$\{encodeURIComponent\(q\)\}`, \{ signal \}/);

  for (const screen of [
    'app/(tabs)/saved.tsx',
    'app/social/index.tsx',
    'app/admin/review.tsx',
    'app/admin/content.tsx',
  ]) {
    const code = src(screen);
    assert.match(code, /useDebouncedValue/, screen);
    assert.match(code, /queryFn:\s*\(\{\s*signal\s*\}\)/, screen);
  }

  const social = src('app/social/index.tsx');
  assert.match(social, /followMut\.isPending && followMut\.variables === l\.user_id/);
  assert.match(social, /joinCommMut\.isPending && joinCommMut\.variables === c\.id/);
  assert.match(social, /copyColMut\.isPending && copyColMut\.variables === c\.id/);
  assert.match(social, /joinChalMut\.isPending && joinChalMut\.variables === ch\.id/);
  assert.match(social, /loading=\{markAllMut\.isPending\}/);
  assert.match(social, /commentsQ\.isError[\s\S]{0,600}Tap to retry/);
  assert.match(social, /discussionsQ\.isError[\s\S]{0,600}Tap to retry/);

  const session = src('app/session.tsx');
  assert.match(session, /const loadAbortRef = useRef<AbortController \| null>\(null\)/);
  assert.match(session, /const aliveRef = useRef\(true\)/);
  assert.match(session, /loadAbortRef\.current\?\.abort\(\)/);
  assert.match(session, /const cancelPending = \(\) =>/);
  assert.match(session, /testID="session-loading-cancel"/);
  assert.match(session, /\/practice\/start\?\$\{sp\.toString\(\)\}`, \{ method: 'POST', signal \}/);
});
