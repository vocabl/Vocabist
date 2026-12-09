// Phase 5 (content quality and learning): honest IPA labels and the session summary's link to
// the approved daily goal. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ipaLine } from '../src/utils/pronunciation.ts';
import { dayMetricRows, goalLabel, homeSummaryKey } from '../src/utils/dailyGoal.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('IPA: labelled transcriptions keep their label; one accent is never shown as the pronunciation', () => {
  assert.equal(ipaLine({ phonetic_us: '/ˈskedʒuːl/', phonetic_uk: '/ˈʃedjuːl/' }), 'US /ˈskedʒuːl/ · UK /ˈʃedjuːl/');
  assert.equal(ipaLine({ phonetic_us: '/əˈbeɪt/', phonetic_uk: '/əˈbeɪt/' }), '/əˈbeɪt/');
  assert.equal(ipaLine({ phonetic_us: '/ɡroʊ/' }), 'US /ɡroʊ/');
  assert.equal(ipaLine({ phonetic_uk: '/ɡrəʊ/' }), 'UK /ɡrəʊ/');
  // unlabelled: labelled only from its own symbols
  assert.equal(ipaLine({ phonetic: '/kəʊˈhɪərənt/' }), 'UK /kəʊˈhɪərənt/');
  assert.equal(ipaLine({ phonetic: '/ˈnɒvɪs/' }), 'UK /ˈnɒvɪs/');
  assert.equal(ipaLine({ phonetic: '/koʊld/' }), 'US /koʊld/');
  assert.equal(ipaLine({ phonetic: '/ˈmɑːrkɪt/' }), 'US /ˈmɑːrkɪt/');
  assert.equal(ipaLine({ phonetic: '/kənˈsaɪs/' }), '/kənˈsaɪs/');          // no accent-specific symbol
  assert.equal(ipaLine({ phonetic: '' }), null);
  assert.equal(ipaLine(null), null);
});

test('every screen that shows IPA uses the shared, labelled line', () => {
  for (const f of ['app/word/[id].tsx', 'app/read/[id].tsx', 'src/components/practice/LessonCard.tsx']) {
    const s = src(f);
    assert.match(s, /import \{[^}]*\bipaLine\b[^}]*\} from '@\/src\/utils\/pronunciation'/, f);
    assert.ok(!/\{(card|lookup|w)\.phonetic\}/.test(s), `${f} shows a raw transcription`);
  }
  assert.ok(!/function ipaLine/.test(src('app/word/[id].tsx')));
});

test('session summary: this session and today are counted separately, with the approved definitions', () => {
  const s = src('src/components/practice/SessionSummary.tsx');
  assert.match(s, /'word' : 'words'\} in this session/);                      // per session, not the daily goal
  assert.ok(!/\} practised\n/.test(s));
  assert.match(s, /<DayMetrics today=\{today\.today\} testID="session-day-metrics" \/>/);
  assert.match(s, /goalLabel\(goalProgress\(today\)\)/);
  const session = src('app/session.tsx');
  // read after /practice/complete, with the clock, and stored under Home's own cache key
  assert.ok(session.indexOf("api<GoalSummary>(`/home/summary?${clockQuery()}`)") > session.indexOf("'/practice/complete'"));
  assert.match(session, /qc\.setQueryData\(homeSummaryKey\(clientClock\(\)\), today\)/);
  assert.match(session, /today=\{todayAfter\}/);
  // the approved goal is unchanged (97f6c62)
  assert.equal(goalLabel({ done: 3, target: 12 }), '3 of 12 words practised today');
  const today = { words_practiced: 5, new_words: 2, reviews: 3, answered: 9, correct: 7 };
  assert.deepEqual(dayMetricRows({ today }).map((r) => [r.label, r.value]),
    [['Words practised today', 5], ['New words learned today', 2], ['Reviews completed today', 3]]);
  assert.equal(homeSummaryKey({ tz: 'UTC', tz_offset: 0 }, '2026-12-09')[0], 'home-summary');
});
