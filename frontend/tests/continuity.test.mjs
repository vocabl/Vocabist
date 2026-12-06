// Learning continuity (server-stored sessions): pure helpers and screen wiring. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  answerFailure, continueHref, continueSubtitle, newRequestId, nextIndexAfter, pickContinue, resultsFrom, resumeIndex,
} from '../src/utils/serverSession.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

const SID = 's1767000000000_0123abcd';
const session = (over = {}) => ({
  session_id: SID, status: 'active', source: 'list', ref: 'a,b,c', revision: 3, total: 4, answered_count: 2,
  correct_count: 1, remaining: 2, skipped: [], next_position: 2, answered: { 0: { correct: true }, 1: { correct: false } },
  questions: ['a', 'b', 'c', 'd'].map((w, i) => ({ word_id: w, headword: w, mode: 'meaning_mcq', attempt_key: `${SID}:${i}` })),
  ...over,
});
const local = { userId: 'u1', source: 'list', ref: 'x', answered: 1, total: 4, updatedAt: 0 };

test('request ids are valid for the server and differ', () => {
  const a = newRequestId();
  assert.match(a, /^[A-Za-z0-9_-]{8,64}$/);
  assert.notEqual(a, newRequestId());
  assert.equal(newRequestId(() => 0), 'r' + 'a'.repeat(23));
});

test('the server decides the next item; the local index is only a fallback', () => {
  assert.equal(resumeIndex(session()), 2);
  assert.equal(resumeIndex(session({ next_position: null })), 4);                 // all done: finish
  assert.equal(nextIndexAfter(0, session({ next_position: 3 })), 3);             // server wins over 0 + 1
  assert.equal(nextIndexAfter(2, session({ next_position: 1 })), 1);             // even backwards (an item left open)
  assert.equal(nextIndexAfter(2, null), 3);                                       // older server
});

test('recorded answers are rebuilt from the server, in question order', () => {
  assert.deepEqual(resultsFrom(session({ answered: { 2: { correct: true }, 0: { correct: false } } })).map((r) => [r.word_id, r.correct]),
    [['a', false], ['c', true]]);
});

test('continue link and wording use only real counts', () => {
  assert.equal(continueHref(session()), `/session?source=list&session=${SID}&ref=a%2Cb%2Cc`);
  assert.equal(continueSubtitle(session()), '2 of 4 answered · 2 questions left');
  assert.equal(continueSubtitle(session({ remaining: 1 })), '2 of 4 answered · 1 question left');
});

test('the server session wins over the copy on this device', () => {
  assert.equal(pickContinue({ session: session(), stored_sessions: true }, false, local).kind, 'server');
  assert.equal(pickContinue({ session: null, stored_sessions: true }, false, local), null);        // finished elsewhere
  assert.deepEqual(pickContinue(undefined, true, local), { kind: 'device', resume: local });      // offline
  assert.deepEqual(pickContinue({ session: null, stored_sessions: false }, false, local), { kind: 'device', resume: local });
  assert.equal(pickContinue(undefined, true, null), null);
  assert.equal(pickContinue({ session: session({ status: 'completed' }) }, false, null), null);
});

test('answer failures: finished elsewhere, out of date, refused, or retry with the same attempt', () => {
  assert.equal(answerFailure(409, 'This session is already finished.'), 'closed');
  assert.equal(answerFailure(409, 'This question is not part of this session any more. Please reopen the session.'), 'reload');
  assert.equal(answerFailure(409, "You've reached today's new-word limit."), 'skip');
  for (const s of [503, 500, undefined]) assert.equal(answerFailure(s, 'x'), 'retry');
});

test('session screen: continues the stored session first, starts idempotently, hides answers', () => {
  const s = src('app/session.tsx');
  assert.match(s, /\/practice\/sessions\/\$\{encodeURIComponent\(id\)\}\/resume/);
  assert.match(s, /sp\.set\('request_id', requestId\)/);
  assert.match(s, /sp\.set\('include_answers', '0'\)/);
  assert.match(s, /const \[requestId\] = useState\(\(\) => newRequestId\(\)\)/);            // one per screen: retries reuse it
  assert.match(s, /if \(s\.status === 'completed'\) \{[\s\S]{0,400}setPhase\('done'\)/);   // never reopened
  assert.match(s, /setIndex\(Math\.min\(resumeIndex\(s\), s\.questions\.length\)\)/);
  assert.match(s, /res\.already_started && \(await openServerSession\(res\.session_id\)\)/);
  assert.match(s, /correctAnswer: res\.correct_answer \|\| q\.answer \|\| ''/);
});

test('session screen: the server position wins, skips are reported, the copy is kept until completion', () => {
  const s = src('app/session.tsx');
  assert.match(s, /serverAfterAnswer\.current = res\.session \?\? null/);
  assert.match(s, /const nextIndex = nextIndexAfter\(index, server\)/);
  assert.match(s, /\/practice\/sessions\/\$\{encodeURIComponent\(sessionId\)\}\/skip/);
  assert.match(s, /attempt_id: q\.attempt_key/);                                          // never a new attempt id
  const fin = s.slice(s.indexOf('const finish = async'));
  assert.ok(fin.indexOf('await clearResume()') < fin.indexOf('} catch {'));               // only after the server confirms
  assert.match(fin, /'active-session'/);
});

test('Home and Practice offer the server session to continue', () => {
  for (const p of ['app/(tabs)/home.tsx', 'app/(tabs)/practice.tsx']) {
    const s = src(p);
    assert.match(s, /api<ActiveSessionResponse>\('\/practice\/sessions\/active'\)/);
    assert.match(s, /pickContinue\(activeQ\.data, activeQ\.isError, resume\)/);
    assert.match(s, /continueSubtitle\(cont\.session\)/);
    assert.match(s, /go\(continueHref\(cont\.session\)\)/);
  }
});

test('the startup fix and sign-out cleanup are untouched', () => {
  const a = src('src/auth/AuthContext.tsx');
  assert.match(a, /clearRecentSearches\(\), clearResume\(\)/);
  assert.match(a, /createSingleFlight/);
});
