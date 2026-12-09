// Phase 7 (Speaking and Listening): playback speeds, retry rules, flagged words, Android
// recording support, the sentence audio index, the level-filtered picker and screen wiring.
// Plain Node, no network, no device: the native audio and speech paths are checked only by
// reading the source here; real playback is checked on the emulator and on phones.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  DEVICE_RATE, DEVICE_SLOW_RATE, FILE_SLOW_RATE, canRecord, canRetrySend, flaggedWords, pickerPath, playbackRates,
  sentenceIndex,
} from '../src/utils/speaking.ts';
import { MODE_LABEL } from '../src/utils/practiceSession.ts';
import { recordingAccent, sourceLine } from '../src/utils/pronunciation.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('slow playback is slower than normal, and normal file playback is never slowed', () => {
  assert.deepEqual(playbackRates(false), { device: DEVICE_RATE, file: 1 });
  assert.deepEqual(playbackRates(true), { device: DEVICE_SLOW_RATE, file: FILE_SLOW_RATE });
  assert.ok(DEVICE_SLOW_RATE < DEVICE_RATE && DEVICE_SLOW_RATE >= 0.5);
  assert.ok(FILE_SLOW_RATE < 1 && FILE_SLOW_RATE >= 0.5);       // below 0.5 recordings become hard to follow
});

test('audio: rate set on every play with pitch correction, slow passed through every source', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /export async function playAudioUrl\(url: string, rate = 1\)/);
  assert.match(a, /setRate\(p, rate\);\s*\/\/ the player is shared/);
  assert.match(a, /p\.setPlaybackRate\(rate, 'high'\)/);
  assert.match(a, /rate: playbackRates\(slow\)\.device/);
  assert.match(a, /speakOnDevice\(headword, accent, slow(, untilDone)?\)/);
  assert.match(a, /speakOnDevice\(sentence, await getPreferredAccent\(\), slow\)/);   // fallback follows the accent
  assert.doesNotMatch(a, /rate: 0\.92/);
});

test('a failed check is offered again only when the service never checked it', () => {
  for (const s of [null, 502, 503, 504]) assert.equal(canRetrySend(s), true, String(s));
  for (const s of [0, 400, 404, 409, 413, 415, 422, 429]) assert.equal(canRetrySend(s), false, String(s));
});

test('flagged words: only words with a known issue, accuracy only when the service gave one', () => {
  const f = flaggedWords([
    { word: 'put', accuracy: 95, issue: null },
    { word: 'it', accuracy: 40.4, issue: 'mispronounced' },
    { word: 'off', accuracy: null, issue: 'missed' },
    { word: 'x', accuracy: 10, issue: 'made_up' },
  ]);
  assert.deepEqual(f.map((w) => [w.word, w.accuracy]), [['it', 40], ['off', null]]);
  assert.match(f[0].text, /sounded different/);
  assert.deepEqual(flaggedWords(null), []);
});

test('Android records AAC: the microphone is offered only when the server can convert it', () => {
  assert.equal(canRecord({ available: true, accepts_compressed: false }, true), false);
  assert.equal(canRecord({ available: true, accepts_compressed: true }, true), true);
  assert.equal(canRecord({ available: true }, true), true);                 // older server without the field
  assert.equal(canRecord({ available: true, accepts_compressed: false }, false), true);   // iOS sends WAV
  assert.equal(canRecord({ available: false, accepts_compressed: true }, true), false);
});

test('sentence audio index matches the stored example order (example, easy example, ...)', () => {
  assert.equal(sentenceIndex('The storm abated.', 'The rain stopped.'), 1);
  assert.equal(sentenceIndex('The storm abated.', null), 0);
  assert.equal(sentenceIndex(null, 'The rain stopped.'), 0);
  assert.equal(sentenceIndex('Same  text.', 'same text.'), 0);              // de-duplicated on the server
});

test('the speaking picker asks for words at the learner level when it is known', () => {
  assert.equal(pickerPath('b1'), '/words?limit=12&cefr=B1');
  assert.equal(pickerPath(null), '/words?limit=12');
  assert.equal(pickerPath('beginner'), '/words?limit=12');
});

test('speaking screen: guards, background, retry, own playback, slow listen, flagged words', () => {
  const s = src('app/speaking/index.tsx');
  assert.match(s, /if \(busy\.current\) return;/);                                     // no double recording
  assert.match(s, /if \(finishing\.current \|\| !recording\.current\) return;/);       // Stop is idempotent
  assert.match(s, /AppState\.addEventListener\('change'/);
  assert.match(s, /Recording stopped because you left the app\. Nothing was sent\./);
  assert.match(s, /getRecordingPermissionsAsync\(\)/);                                 // back from Settings
  assert.match(s, /testID="speaking-permission-retry"/);
  assert.match(s, /if \(!canRetrySend\(code\)\)/);
  assert.match(s, /testID="speaking-play-mine"/);
  assert.match(s, /testID="speaking-listen-slow"/);
  assert.match(s, /testID="speaking-listen-again-slow"/);
  assert.match(s, /flaggedWords\(result\.words\)/);
  assert.match(s, /canAssess\(status, COMPRESSED_RECORDING\)/);
  assert.match(s, /pickerPath\(level\)/);
  assert.match(s, /sentenceIndex\(w\.example, w\.easy_example\)/);
  assert.match(s, /does not change your progress or daily goal/);
  // still exactly one permission request, and only from start()
  assert.equal((s.match(/requestRecordingPermissionsAsync\(/g) || []).length, 1);
  // speaking never posts answers or progress
  assert.doesNotMatch(s, /\/answer|\/progress|\/sessions/);
});

test('listening: slower replay, sentence prompts and their label', () => {
  const l = src('src/components/practice/ListenPrompt.tsx');
  assert.match(l, /testID="listen-slow"/);
  assert.match(l, /playExampleSentence\(wordId, sentence, exampleIndex \?\? 0, slow\)/);
  const sess = src('app/session.tsx');
  assert.match(sess, /sentence=\{q\.audio_kind === 'sentence' \? q\.sentence : null\} exampleIndex=\{q\.example_index\}/);
  assert.equal(MODE_LABEL.listening_sentence, 'Listen to a sentence');
  const p = src('src/components/word/PronunciationControls.tsx');
  assert.match(p, /testID="pron-slow"/);
  assert.match(p, /sourceLine\(source, played, slow\)/);
});

test('the source line names the accent that really played, never a guessed one', () => {
  const a = { us_url: 'https://x/us.mp3', uk_url: null, url: 'https://x/a.mp3' };
  assert.equal(recordingAccent(a, a.us_url), 'us');
  assert.equal(recordingAccent(a, a.url), null);                         // unknown accent stays unlabelled
  assert.equal(recordingAccent(null, 'x'), null);
  assert.equal(sourceLine('dictionary', 'us', false), 'US recording');  // asked for UK, only US existed
  assert.equal(sourceLine('dictionary', 'uk', true), 'UK recording, slowed down');
  assert.equal(sourceLine('dictionary', null, false), 'Recorded pronunciation (accent not stated)');
  assert.equal(sourceLine('generated', null, false), 'Generated voice (American English)');
  assert.equal(sourceLine('device', null, true), "Your device's voice, slowed down");
  assert.match(src('src/utils/audio.ts'), /played: recordingAccent\(a, recorded\)/);
});
