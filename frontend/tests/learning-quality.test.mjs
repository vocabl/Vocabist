// Historical video 2 follow-up: sentence feedback issue types and pronunciation cleanup.
// Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { feedbackSections, improvementTitle, verdictLine } from '../src/utils/learning.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

const ACHIEVE = {
  your_sentence: 'I want to achieve big',
  did_well: { text: 'You used “achieve” in a sentence of your own.', source: 'verified' },
  improvement: { text: 'Add a noun after “big”, for example “big things”.', source: 'verified' },
  improvement_type: 'unnatural',
  natural_version: { text: 'I want to achieve big things.', source: 'verified' },
  why: { text: '“Achieve” needs an object.', source: 'verified' },
  alternatives: [
    { text: 'I want to achieve great things.', source: 'verified' },
    { text: 'I want to achieve a lot.', source: 'verified' },
  ],
  polish: { text: 'End the sentence with a full stop, question mark or exclamation mark.', source: 'verified' },
  verdict: { type: 'unnatural', label: 'Recommended change', required: false,
    message: 'Your meaning is clear. A small change would make it sound more natural.' },
  try_again: { prompt: 'Rewrite your sentence with the improvement, in your own words.' },
};

test('the improvement title says whether a change is required, recommended or optional', () => {
  assert.equal(improvementTitle('grammar_error'), 'Grammar to fix');
  assert.equal(improvementTitle('word_usage'), 'Word choice to fix');
  assert.equal(improvementTitle('unnatural'), 'Recommended change');
  assert.equal(improvementTitle('style'), 'Optional polish');
  assert.equal(improvementTitle(undefined), 'One improvement');     // older servers
});

test('"achieve big": recommended change, a natural version, two alternatives, polish kept separate', () => {
  const s = feedbackSections(ACHIEVE);
  assert.deepEqual(s.map((x) => x.key),
    ['your_sentence', 'did_well', 'improvement', 'natural_version', 'why', 'alternatives', 'polish']);
  assert.equal(s.find((x) => x.key === 'improvement').title, 'Recommended change');
  assert.equal(s.find((x) => x.key === 'alternatives').text, 'I want to achieve great things.\nI want to achieve a lot.');
  assert.equal(s.find((x) => x.key === 'polish').title, 'Optional polish');
  assert.match(verdictLine(ACHIEVE), /meaning is clear/);
  assert.equal(verdictLine({ ...ACHIEVE, verdict: null }), null);
});

test('the sentence panel shows the verdict line and the alternatives', () => {
  const panel = src('src/components/UseItPanel.tsx');
  assert.match(panel, /verdictLine\(fb\.feedback\)/);
  assert.match(panel, /testID="use-it-verdict"/);
  assert.match(panel, /sec\.key === 'alternatives'/);
});

test('pronunciation: leaving a word or a listening question cancels its pending playback', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /let playSeq = 0;\nconst guard = createPlaybackGuard\(\(\) => stopAudio\(\), \{ get: \(\) => playSeq, set: \(n\) => \{ playSeq = n; \} \}\);/);
  assert.match(a, /export function cancelPlayback\(seq: number \| null \| undefined\): void \{\s*guard\.cancel\(seq\);/);
  // word and example-sentence playback both go through the same guard and fallback runner
  assert.match(a, /playWordPronunciation[\s\S]{0,400}const token = guard\.begin\(\);/);
  assert.match(a, /playExampleSentence[\s\S]{0,300}const token = guard\.begin\(\);[\s\S]{0,200}return runFallback\(/);
  assert.equal((a.match(/await runFallback\(steps, current\)/g) || []).length, 1);
  // existing protections kept: start timeout, metadata timeout + negative cache, shared downloads
  assert.match(a, /const START_TIMEOUT_MS = 4500;/);
  assert.match(a, /const AUDIO_META_TIMEOUT_MS = 7000;/);
  assert.match(a, /const NEGATIVE_META_TTL_MS = 30_000;/);
  assert.match(a, /const downloads = new Map<string, Promise<string \| null>>\(\);/);
  for (const file of ['src/components/word/PronunciationControls.tsx', 'src/components/practice/ListenPrompt.tsx']) {
    const c = src(file);
    assert.match(c, /playSeqRef\.current = currentPlaySeq\(\)/, file);
    assert.match(c, /cancelPlayback\(playSeqRef\.current\)/, file);
    assert.match(c, /withDeadline\(pending, PLAY_DEADLINE_MS/, file);
  }
  const lp = src('src/components/practice/ListenPrompt.tsx');
  assert.match(lp, /catch \{[\s\S]{0,200}setFailed\(true\)/);
  // live() = still mounted and still this component's latest tap (a new question makes older taps stale)
  assert.match(lp, /const live = \(\) => aliveRef\.current && reqRef\.current === myReq;/);
  assert.match(lp, /finally \{\s*if \(live\(\)\) setLoading\(false\);/);
});

test('informal English and accepted variants are shown as a note, not a correction', () => {
  const s = feedbackSections({
    your_sentence: "I ain't going there.", did_well: null, improvement: null, natural_version: null, why: null,
    note: { text: '“Ain\'t” is informal.', source: 'verified' }, improvement_type: null,
    verdict: { type: 'acceptable', label: 'Looks good', required: false, message: 'Your sentence is correct.' },
    try_again: { prompt: 'Write a new sentence.' },
  });
  assert.deepEqual(s.map((x) => x.key), ['your_sentence', 'note']);
  assert.equal(s[1].title, 'Good to know');
});

test('session summary: skipped questions are counted on screen, never as answers', () => {
  const session = src('app/session.tsx');
  assert.match(session, /if \(!feedback && q && isScored\(q\)\) setNotCounted\(\(n\) => n \+ 1\);/);
  assert.match(session, /notCounted=\{notCounted\}/);
  const summary = src('src/components/practice/SessionSummary.tsx');
  assert.match(summary, /testID="session-not-counted"/);
  assert.match(summary, /notCountedLine\(notCounted\)/);
  // the numbers themselves still come only from the server's recorded answers
  assert.match(session, /setSummary\(\{ data: data \?\? localSummary\(finalResults, questions\), localOnly: !data \}\)/);
});
