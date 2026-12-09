// Home dashboard (WP3): the daily goal, the day's metrics and the section structure.
// Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  dailyTarget,
  dayMetricRows,
  dayMetrics,
  GOAL_EXPLANATION,
  METRIC_LABELS,
  goalA11yLabel,
  goalLabel,
  goalNote,
  goalProgress,
  homeSummaryKey,
  isStale,
  localDay,
  pickContinuation,
  planNote,
} from '../src/utils/dailyGoal.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const summary = (done, target, today = {}, minutes = 10) => ({
  date: '2026-12-06',
  goal: { done, target, daily_minutes: minutes },
  today: { words_practiced: done, new_words: 0, reviews: done, answered: done * 2, correct: done, ...today },
});

test('1. the goal counts words, with the server rule for the target', () => {
  const g = goalProgress(summary(4, 12));
  assert.equal(goalLabel(g), '4 of 12 words practised today');
  assert.equal(goalA11yLabel(g), 'Daily goal: 4 of 12 words practised today');
  for (const [m, w] of [[5, 6], [10, 12], [15, 18], [20, 24], [30, 36], [null, 12], [1, 5]]) assert.equal(dailyTarget(m), w);
  assert.match(src('../backend/home_summary.py'), /return max\(5, round\(\(daily_minutes or 10\) \* 1\.2\)\)/);
  assert.match(src('app/settings/learning.tsx'), /const wordsFor = dailyTarget;/);
});

test('2. a new student starts at zero with the whole goal to go', () => {
  const s = summary(0, 12, { words_practiced: 0, reviews: 0, answered: 0 });
  const g = goalProgress(s);
  assert.deepEqual([g.done, g.remaining, g.complete, g.fraction], [0, 12, false, 0]);
  assert.equal(goalNote(g, s), '12 words to go · about 10 min left');
});

test('3. reaching the target completes the goal and reports what was done', () => {
  const s = summary(12, 12, { words_practiced: 15 });
  const g = goalProgress(s);
  assert.equal(g.complete, true);
  assert.equal(g.minutesLeft, 0);
  assert.equal(goalNote(g, s), 'You practised 15 words today.');
  // done is never above the target, even if the server sent more
  assert.equal(goalProgress(summary(20, 12)).done, 12);
  assert.equal(goalProgress(summary(0, 0)).complete, false);
});

test('4. the time left is estimated from the time budget, never 0 while words remain', () => {
  assert.equal(goalProgress(summary(4, 12)).minutesLeft, 7);           // 8 words x 10 min / 12
  assert.equal(goalProgress(summary(11, 12)).minutesLeft, 1);          // ceil(0.83)
  assert.equal(goalProgress(summary(0, 24, {}, 20)).minutesLeft, 20);
  assert.equal(goalNote(goalProgress(summary(11, 12)), summary(11, 12)), '1 word to go · about 1 min left');
});

test('5. words learned and reviews completed are separate and never double counted', () => {
  const m = dayMetrics(summary(7, 12, { words_practiced: 7, new_words: 3, reviews: 4, answered: 19 }));
  assert.deepEqual(m, { wordsPractised: 7, wordsLearned: 3, reviewsCompleted: 4, questionsAnswered: 19 });
  assert.equal(m.wordsLearned + m.reviewsCompleted, m.wordsPractised);
  const card = src('src/components/learning/DailyGoalCard.tsx');
  assert.match(card, /<DayMetrics today=\{today\} explain \/>/);
  assert.equal((src('app/(tabs)/home.tsx').match(/today=\{s\.today\}/g) || []).length, 2);
});

test('6. a new local day uses a new cache key, and an old response is refreshed', () => {
  const clock = { tz: 'Europe/London', tz_offset: 0 };
  const before = localDay(new Date(2026, 11, 6, 23, 59, 30));
  const after = localDay(new Date(2026, 11, 7, 0, 0, 30));
  assert.equal(before, '2026-12-06');
  assert.equal(after, '2026-12-07');
  assert.notDeepEqual(homeSummaryKey(clock, before), homeSummaryKey(clock, after));
  assert.equal(isStale({ date: '2026-12-06' }, after), true);
  assert.equal(isStale({ date: '2026-12-07' }, after), false);
  assert.equal(isStale(null, after), false);
  const h = src('app/(tabs)/home.tsx');
  assert.match(h, /const day = useLocalDay\(\);/);
  assert.match(h, /queryKey: homeSummaryKey\(clientClock\(\), day\)/);
  assert.match(h, /queryKey: \['mission', day\]/);
  assert.match(h, /queryKey: \[\.\.\.planQueryKey\(\), day\]/);
  assert.match(h, /isStale\(summaryQ\.data, day\)/);
  const hook = src('src/hooks/useLocalDay.ts');
  assert.match(hook, /AppState\.addEventListener\('change'/);
  assert.match(hook, /setTimeout\(check/);
});

test('7. the cache key follows the time zone and every request sends the clock', () => {
  const d = '2026-12-06';
  assert.deepEqual(homeSummaryKey({ tz: 'Asia/Kolkata', tz_offset: -330 }, d), ['home-summary', 'Asia/Kolkata', -330, d]);
  assert.deepEqual(homeSummaryKey({ tz: null, tz_offset: 300 }, d), ['home-summary', '', 300, d]);
  assert.notDeepEqual(homeSummaryKey({ tz: 'Asia/Kolkata', tz_offset: -330 }, d), homeSummaryKey({ tz: 'Europe/Paris', tz_offset: -60 }, d));
  for (const f of ['app/(tabs)/home.tsx', 'app/(tabs)/practice.tsx', 'app/(tabs)/profile.tsx']) {
    assert.match(src(f), /api<Summary>\(`\/home\/summary\?\$\{clockQuery\(\)\}`\)/, f);
  }
});

test('8. Home, Practice and Profile read one cached summary and show the same goal', () => {
  for (const f of ['app/(tabs)/home.tsx', 'app/(tabs)/practice.tsx', 'app/(tabs)/profile.tsx', 'app/settings/learning.tsx']) {
    const s = src(f);
    assert.match(s, /homeSummaryKey\(clientClock\(\), day\)/, f);
    assert.ok(!/queryKey: \['home-summary', tz/.test(s), `${f} has its own summary key`);
  }
  assert.match(src('app/(tabs)/profile.tsx'), /goal\.complete \? "Today's goal is done" : goalLabel\(goal\)/);
  assert.match(src('app/settings/learning.tsx'), /\{goalLabel\(goal\)\}/);
  assert.match(src('app/(tabs)/practice.tsx'), /goalLabel\(goalProgress\(sm\)\)/);
  assert.match(src('src/components/learning/DailyGoalCard.tsx'), /goalLabel\(\{ done, target \}\)/);
  // the old "steps" count of the plan is not shown as the goal any more
  const h = src('app/(tabs)/home.tsx');
  assert.ok(!/unit="steps"/.test(h));
  assert.ok(!/done=\{plan\.done_items\}/.test(h));
  assert.ok(!/\bunit\b/.test(src('src/components/learning/DailyGoalCard.tsx')));
});

test('9. one continuation, most relevant first; one recommendation', () => {
  const all = { sessionHref: '/session?resume=1', pathHref: '/paths/p1', wordHref: '/word/w1' };
  assert.deepEqual(pickContinuation(all), { kind: 'session', href: '/session?resume=1' });
  assert.deepEqual(pickContinuation({ ...all, sessionHref: null }), { kind: 'path', href: '/paths/p1' });
  assert.deepEqual(pickContinuation({ sessionHref: null, pathHref: null, wordHref: '/word/w1' }), { kind: 'word', href: '/word/w1' });
  assert.equal(pickContinuation({ sessionHref: null, pathHref: null, wordHref: null }), null);
  const h = src('app/(tabs)/home.tsx');
  assert.equal((h.match(/<SectionHeader title="Continue learning" \/>/g) || []).length, 1);
  // recommendation, else a reading, else a path to start: never more than one
  assert.match(h, /\{rec \? \([\s\S]*?\) : reading \? \([\s\S]*?\) : !path && s && !isNew && nextQ\.data \? \(/);
});

test('10. Home keeps its loading, empty and error states and a small Discover selection', () => {
  const h = src('app/(tabs)/home.tsx');
  for (const id of ['home-offline', 'home-retry', 'summary-error', 'reviews-empty', 'reviews-due-card', 'progress-empty', 'home-topics-rail']) {
    assert.match(h, new RegExp(`testID(="|: ')${id}`), id);
  }
  assert.match(h, /<Skeleton height=\{300\}/);
  assert.match(h, /topics\.slice\(0, HOME_TOPICS\)/);
  assert.match(h, /const HOME_TOPICS = 5;/);
  assert.match(h, /testID: 'home-see-all-topics'/);
  // levels and exams live in Discover
  assert.ok(!/home-level-/.test(h));
  assert.ok(!/active-exam-card/.test(h));
  // texts the emulator driver waits for
  assert.match(h, /"See today's plan"/);
  assert.match(h, /title="Explore vocabulary"/);
  assert.equal(planNote(null), null);
  assert.equal(planNote({ completed: true, total_items: 4 }), 'Come back tomorrow for your next plan.');
  assert.equal(planNote({ completed: false, total_items: 0 }), 'Nothing planned today.');
  assert.equal(planNote({ completed: false, total_items: 4 }), null);
});

test('11. three metrics, labelled the same on Home, Practice and Profile; never called "words learned"', () => {
  assert.deepEqual(Object.values(METRIC_LABELS), ['Words practised today', 'New words learned today', 'Reviews completed today']);
  const rows = dayMetricRows(summary(7, 12, { words_practiced: 7, new_words: 3, reviews: 4 }));
  assert.deepEqual(rows.map((r) => [r.key, r.value]), [['wordsPractised', 7], ['wordsLearned', 3], ['reviewsCompleted', 4]]);
  assert.match(GOAL_EXPLANATION, /counts once a day/);
  assert.match(GOAL_EXPLANATION, /time zone/);
  assert.ok(!/learned/i.test(goalLabel({ done: 1, target: 5 })));
  assert.match(src('src/components/learning/DayMetrics.tsx'), /dayMetricRows\(\{ today \}\)/);
  assert.match(src('app/(tabs)/practice.tsx'), /<DayMetrics today=\{sm\.today\}/);
  assert.match(src('app/(tabs)/profile.tsx'), /<DayMetrics today=\{s!\.today\}/);
  // the lifetime total is labelled as such, so it is not read as today's goal
  assert.match(src('app/(tabs)/profile.tsx'), /label="words learned in total"/);
});

test('12. the server counts each word once per local day and keeps history', () => {
  const py = src('../backend/home_summary.py');
  assert.match(py, /practiced_today: set = \{wid for wid, d in first_day\.items\(\) if d == today\}/);
  assert.match(py, /practiced_today\.add\(props\["word_id"\]\)/);
  assert.match(py, /"done": min\(target, len\(practiced_today\)\)/);
  assert.match(py, /reviews_today = len\(practiced_today\) - new_today/);
  assert.match(py, /d = event_local_day\(e, tz\)/);
});
