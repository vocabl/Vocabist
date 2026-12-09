// Phase 6: speaking, expressions, comparisons and screen wiring. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  audioDataUrl, languageLabel, metricRows, resultSummary, speakingError, wordIssues,
} from '../src/utils/speaking.ts';
import { comparisonPair, hasUsageBlock, practiseHref } from '../src/utils/expressions.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('speaking shows only the metrics the provider returned', () => {
  assert.deepEqual(metricRows({ accuracy: 82 }).map((m) => m.key), ['accuracy']);
  assert.deepEqual(metricRows({ completeness: 100, pronunciation: 88 }).map((m) => m.key), ['pronunciation', 'completeness']);
  assert.deepEqual(metricRows(null), []);
  assert.deepEqual(wordIssues([{ word: 'it', accuracy: 40, issue: 'mispronounced' }, { word: 'put', accuracy: 95, issue: null }]),
    ['“it” sounded different from the expected pronunciation.']);
  assert.match(resultSummary({ scores: { pronunciation: 90 } }), /^Clear pronunciation/);
  assert.doesNotMatch(resultSummary({ scores: { pronunciation: 90 } }), /native/i);
  assert.equal(resultSummary({ scores: {} }), 'The speech service checked your recording.');
});

test('accent label is honest about the model used', () => {
  assert.equal(languageLabel({ language: 'en-GB', default_used: false }), 'Checked against British English');
  assert.match(languageLabel({ language: 'en-US', default_used: true }), /International English has no separate model/);
});

test('uploads are audio data URLs and errors are explained', () => {
  assert.equal(audioDataUrl('AAA', 'file:///x/rec.m4a'), 'data:audio/mp4;base64,AAA');
  assert.equal(audioDataUrl('AAA', 'file:///x/rec.wav'), 'data:audio/wav;base64,AAA');
  assert.match(speakingError(null), /offline/);
  assert.match(speakingError(429), /limit/);
  assert.match(speakingError(503), /listen and repeat/);
  assert.match(speakingError(413), /30 seconds/);
});

test('expressions practice set and usage block', () => {
  const it = (id, state) => ({ id, headword: id, entry_type: 'phrasal_verb', state, state_label: state });
  assert.equal(practiseHref([it('a', 'mastered'), it('b', 'new'), it('c', 'learning')]), '/session?source=list&ref=c,b');
  assert.equal(practiseHref([it('a', 'mastered')]), null);
  assert.equal(comparisonPair({ headwords: ['borrow', 'lend'] }), 'borrow · lend');
  assert.equal(hasUsageBlock({}, null), false);
  assert.equal(hasUsageBlock({ dialogue: [{ speaker: 'A', text: 'b' }] }, null), true);
  assert.equal(hasUsageBlock({}, 'Separable: put it off'), true);
});

test('speaking records only on tap, deletes the file and has no unknown-accent labels', () => {
  const s = src('app/speaking/index.tsx');
  assert.match(s, /const start = async \(\) => \{[\s\S]*requestRecordingPermissionsAsync/);   // permission on Record only
  assert.doesNotMatch(s, /useEffect\(\(\) => \{\s*requestRecordingPermissionsAsync/);
  // Phase 7 (speech): the file is kept for "Play my recording" and deleted on the next recording or on leaving
  // Learning Experience Expansion: Stop keeps the file on the phone; it is sent only from Send
  assert.match(s, /keepRecording\(uri\);\s*\/\/ stays on this phone; it leaves it only if the learner taps Send/);
  assert.match(s, /discard\(myRecordingRef\.current\)/);
  assert.match(s, /testID="speaking-unavailable"/);
  assert.match(s, /testID="speaking-cancel"/);
  const app = JSON.parse(src('app.json'));
  const audio = app.expo.plugins.find((p) => Array.isArray(p) && p[0] === 'expo-audio');
  assert.match(audio[1].microphonePermission, /only while you record/);
  assert.ok(!app.expo.android.blockedPermissions.includes('android.permission.RECORD_AUDIO'));
  // a plugin with microphonePermission: false strips RECORD_AUDIO from the manifest (expo-image-picker did)
  for (const p of app.expo.plugins.filter((x) => Array.isArray(x))) assert.notEqual(p[1]?.microphonePermission, false, p[0]);
});

test('new screens are wired to server endpoints', () => {
  assert.match(src('app/expressions/index.tsx'), /\/expressions/);
  assert.match(src('app/comparisons/[id].tsx'), /\/comparisons\/\$\{id\}\/check/);
  assert.match(src('app/scenarios/[id].tsx'), /\/scenarios\/\$\{id\}\/respond/);
  assert.match(src('app/word/[id].tsx'), /testID="section-usage"/);
  assert.match(src('app/word/[id].tsx'), /\/speaking\?word=/);
  assert.match(src('app/admin/comparisons.tsx'), /publishComparison\(x\.id, !!reviewed\[x\.id\]\)/);
  assert.match(src('app/admin/review.tsx'), /'phrasal verb', 'idiom', 'expression'/);
});
