// Daily plan (mobile side): presentation helpers and screen wiring. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  activitySessionHref,
  afterSession,
  backlogLine,
  clientClock,
  clientTimeZone,
  clockBody,
  clockQuery,
  deferredLine,
  nextActivity,
  nextLine,
  planPath,
  planQueryKey,
  primaryPlanAction,
  streakLine,
  tzOffset,
} from '../src/utils/dailyPlan.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

function act(id, done, total, extra = {}) {
  return {
    id, kind: id, title: { review: 'Review due words', new: 'Learn new words', context: 'Use words in context' }[id] ?? id,
    description: '', mode: null, word_ids: [], done, total, remaining_word_ids: [], completed: done >= total,
    estimated_minutes: 3, estimated_minutes_left: total - done, ...extra,
  };
}

function plan(activities, over = {}) {
  const done = activities.reduce((n, a) => n + a.done, 0);
  const total = activities.reduce((n, a) => n + a.total, 0);
  const next = activities.find((a) => !a.completed);
  return {
    date: '2026-12-06', is_new_student: false, target: 12, estimated_minutes: 8, review_backlog: 0,
    activities, done_items: done, total_items: total, completed: total > 0 && done >= total,
    next_activity: next ? next.id : null, minutes_left: 3, deferred_items: 0, new_words_left: 8, timezone: 'Asia/Kolkata', accuracy: null, reviews_due: 0,
    streak: { current: 0, longest: 0, today_counted: false, min_words: 5 },
    week: { days: [], qualified_days: 0, of: 7 }, mastery: { learned: 0, mastered: 0 }, next_milestone: null,
    ...over,
  };
}

test('primary action: start, continue, done, empty', () => {
  const fresh = plan([act('new', 0, 8), act('context', 0, 2)], { is_new_student: true });
  assert.deepEqual(primaryPlanAction(fresh), { label: 'Start your first session', href: '/session?source=plan&ref=new', kind: 'start' });
  const returning = plan([act('review', 0, 4), act('new', 0, 6)]);
  assert.equal(primaryPlanAction(returning).label, "Start today's plan");
  const half = plan([act('review', 4, 4), act('new', 1, 6)]);
  assert.deepEqual(primaryPlanAction(half), { label: 'Continue learning', href: '/session?source=plan&ref=new', kind: 'continue' });
  const done = plan([act('review', 4, 4)]);
  assert.equal(primaryPlanAction(done).kind, 'done');
  assert.equal(primaryPlanAction(done).href, null);
  assert.equal(primaryPlanAction(plan([])).kind, 'empty');
  assert.equal(primaryPlanAction(null).kind, 'empty');
});

test('next activity and recommendation line', () => {
  const p = plan([act('review', 4, 4), act('new', 2, 6)]);
  assert.equal(nextActivity(p).id, 'new');
  assert.equal(nextLine(p), 'Next: Learn new words · 4 left · about 4 min');
  assert.equal(nextLine(plan([act('review', 1, 1)])), null);
});

test('streak lines', () => {
  const base = plan([act('new', 0, 8)]);
  assert.equal(streakLine(base), 'Practise 5 words today to start a streak.');
  assert.equal(streakLine({ ...base, streak: { current: 3, longest: 5, today_counted: false, min_words: 5 } }),
    '3 days in a row. Practise 5 words today to keep it.');
  assert.equal(streakLine({ ...base, streak: { current: 1, longest: 5, today_counted: true, min_words: 5 } }),
    '1 day in a row. Today counts.');
});

test('missed-day backlog is explained, not hidden', () => {
  assert.equal(backlogLine(plan([act('review', 0, 12)], { review_backlog: 28 })),
    '28 more reviews will come in the next days, so today stays manageable.');
  assert.equal(backlogLine(plan([act('review', 0, 3)])), null);
});

test('after a plan session: continue with the next activity or show completion', () => {
  const mid = afterSession(plan([act('review', 4, 4), act('context', 0, 2)]));
  assert.equal(mid.title, '4 of 6 done today');
  assert.deepEqual(mid.action, { label: 'Continue: Use words in context', href: '/session?source=plan&ref=context', kind: 'continue' });
  const fin = afterSession(plan([act('review', 4, 4)]));
  assert.equal(fin.title, "Today's plan is complete");
  assert.equal(fin.action, null);
  assert.deepEqual(afterSession(null), { title: '', action: null });
});

test('clock: IANA zone plus offset; zone omitted only when unknown', () => {
  const zone = clientTimeZone();
  assert.ok(zone === null || /^[A-Za-z]/.test(zone));
  const c = clientClock(new Date('2026-12-06T00:00:00Z'));
  assert.equal(c.tz_offset, new Date('2026-12-06T00:00:00Z').getTimezoneOffset());
  assert.equal(clockQuery({ tz: 'Asia/Kolkata', tz_offset: -330 }), 'tz=Asia%2FKolkata&tz_offset=-330');
  assert.equal(clockQuery({ tz: null, tz_offset: 300 }), 'tz_offset=300');
  assert.deepEqual(clockBody({ tz: 'America/New_York', tz_offset: 240 }), { tz: 'America/New_York', tz_offset: 240 });
  assert.deepEqual(clockBody({ tz: null, tz_offset: 0 }), { tz_offset: 0 });
  assert.equal(planPath({ tz: 'Asia/Kolkata', tz_offset: -330 }), '/plan/today?tz=Asia%2FKolkata&tz_offset=-330');
  assert.deepEqual(planQueryKey({ tz: 'Asia/Kolkata', tz_offset: -330 }), ['plan-today', 'Asia/Kolkata', -330]);
  assert.equal(activitySessionHref('new'), '/session?source=plan&ref=new');
  assert.equal(typeof tzOffset(), 'number');
});

test('DST: the offset is read at request time, so it changes across a transition', () => {
  // Same zone, two instants either side of a DST change (if the test machine has DST).
  const winter = clientClock(new Date('2026-01-15T12:00:00Z')).tz_offset;
  const summer = clientClock(new Date('2026-07-15T12:00:00Z')).tz_offset;
  assert.equal(winter, new Date('2026-01-15T12:00:00Z').getTimezoneOffset());
  assert.equal(summer, new Date('2026-07-15T12:00:00Z').getTimezoneOffset());
});

test('deferred new words are explained', () => {
  assert.equal(deferredLine(plan([act('new', 0, 3)], { deferred_items: 5 })),
    "5 new words moved to tomorrow: today's new-word limit is used.");
  assert.equal(deferredLine(plan([act('new', 0, 3)])), null);
});

test('session screen sends the clock on start, answer and completion, and refreshes the plan', () => {
  const s = src('app/session.tsx');
  assert.match(s, /if \(clock\.tz\) sp\.set\('tz', clock\.tz\);/);
  assert.match(s, /sp\.set\('tz_offset', String\(clock\.tz_offset\)\);/);
  assert.match(s, /response_time_ms: Date\.now\(\) - shownAt\.current, \.\.\.clockBody\(\),/);
  assert.equal((s.match(/\.\.\.clockBody\(\)/g) || []).length, 2);   // answer + complete
  assert.match(s, /'plan-today'/);
  assert.match(s, /afterSession\(planAfter\)/);
});

test('plan sessions are resumable and have their own titles', () => {
  assert.match(src('src/utils/resume.ts'), /new Set\(\['plan',/);
  const ps = src('src/utils/practiceSession.ts');
  assert.match(ps, /if \(source === 'plan'\)/);
  for (const k of ['review', 'weak', 'new', 'context', 'recall']) assert.match(ps, new RegExp(`\\b${k}: \\{ title:`));
});

test('Home uses the plan for the daily card and keeps the previous card as a fallback', () => {
  const h = src('app/(tabs)/home.tsx');
  assert.match(h, /api<DailyPlan>\(planPath\(\)\)/);
  assert.match(h, /\/home\/summary\?\$\{clockQuery\(\)\}/);
  assert.match(h, /\/mission\?\$\{clockQuery\(\)\}/);
  assert.match(h, /primaryPlanAction\(plan\)/);
  assert.match(h, /go\('\/plan'\)/);
  assert.match(h, /: summaryQ\.isLoading \|\| \(missionQ\.isLoading && !s\) \?/); // old path still there
});

test('Progress sends the same clock as Home and the plan (zone + offset)', () => {
  const p = src('app/progress.tsx');
  assert.match(p, /\/progress\/overview\?\$\{clockQuery\(clock\)\}/);
  assert.match(p, /queryKey: \['progress-overview', clock\.tz \?\? '', clock\.tz_offset\]/);
  assert.ok(!/getTimezoneOffset\(\)/.test(p));
});

test('plan screen exists with progress, activities and consistency', () => {
  const p = src('app/plan.tsx');
  for (const id of ['plan-progress', 'plan-primary', 'plan-consistency', 'plan-error', 'plan-backlog']) {
    assert.match(p, new RegExp(`testID="${id}"`));
  }
  assert.match(p, /activitySessionHref\(a\.id\)/);
  assert.ok(!/\bfetch\(/.test(p), 'uses the shared API client');
});

test('every client call to a local-day endpoint sends the clock', () => {
  const files = ['app/(tabs)/home.tsx', 'app/(tabs)/practice.tsx', 'app/(tabs)/profile.tsx', 'app/mission.tsx',
    'app/session.tsx', 'app/plan.tsx'];
  for (const f of files) {
    const code = src(f);
    for (const m of code.matchAll(/api<[^>]+>\(\s*[`'"](\/(?:home\/summary|mission|practice\/overview|plan\/today)[^`'"]*)/g)) {
      assert.match(m[1], /clockQuery\(\)|planPath/, `${f}: ${m[1]}`);
    }
    assert.ok(!/tz_offset=\$\{/.test(code), `${f} builds an offset-only query`);
  }
});

test('a refused answer (409) skips the question instead of looping on retry', () => {
  const s = src('app/session.tsx');
  // 409 -> 'skip' unless the session is finished elsewhere or out of date (tests/continuity.test.mjs).
  assert.match(s, /answerFailure\(e\.status, e\.message\)/);
  assert.match(s, /if \(kind === 'skip'\) \{[\s\S]{0,300}advance\(\);\s*return;/);
  assert.match(s, /newLimitReached \? "Today's new words are done"/);
});

test('plan screen explains deferred new words', () => {
  assert.match(src('app/plan.tsx'), /testID="plan-deferred"/);
});
