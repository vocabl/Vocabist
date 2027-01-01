// Learn New Words intro, audio preparation and the Listen & Repeat recorder. Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  cacheFileName, introCoverage, introPreview, introWords, mapLimit, playingLabel, prepLine, sessionMinutes,
} from '../src/utils/audioPrep.ts';
import { canAssess, canRecord, clock, recordingStep } from '../src/utils/speaking.ts';
import { UNAVAILABLE_TEXT } from '../src/utils/capabilities.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

const card = (headword, extra = {}) => ({ headword, ...extra });
const QS = [
  { word_id: 'w1', teach: true, card: card('resilient', { simple_definition: 'able to recover quickly', phonetic: '/rɪˈzɪliənt/',
    example: 'Children are often resilient.', cefr: 'b2', part_of_speech: 'adjective' }) },
  { word_id: 'w1', card: card('resilient') },
  { word_id: 'w2', card: card('borrow', { simple_definition: 'take and give back' }) },     // review word: tested, not taught
  { word_id: 'w3', teach: true, card: card('candid', { easy_meaning: 'honest' }) },
  { word_id: 'w4', teach: true, reinforce: true, card: card('vivid') },                      // a recap is not new
];

test('intro words: once each, in order, only data the questions carry', () => {
  const w = introWords(QS);
  assert.deepEqual(w.map((x) => x.headword), ['resilient', 'borrow', 'candid', 'vivid']);
  assert.equal(w[0].cefr, 'B2');
  assert.equal(w[2].meaning, 'honest');
  assert.equal(w[2].phonetic, null);                         // nothing invented
  assert.equal(introWords([{ word_id: '', card: card('x') }, { word_id: 'a', card: {} }]).length, 0);
});

test('the preview never shows or plays review words (answer-leak rule)', () => {
  const { preview, reviewCount } = introPreview(QS);
  assert.deepEqual(preview.map((x) => x.word_id), ['w1', 'w3']);
  assert.equal(reviewCount, 2);
  assert.deepEqual(introCoverage(preview), { meanings: 2, pronunciations: 1, examples: 1 });
  const s = src('app/session.tsx');
  assert.match(s, /const intro = useMemo\(\(\) => introPreview\(questions\), \[questions\]\)/);
  assert.match(s, /playAllWords\(intro\.preview,/);
  assert.match(s, /They are not shown here, so the questions still test you\./);
});

test('intro layout: illustration, stats, word cards with indicators, Start fixed below the scroll', () => {
  const s = src('app/session.tsx');
  assert.match(s, /<IntroIllustration height=\{104\} \/>/);
  assert.match(s, /testID="intro-preview"/);
  assert.match(s, /testID="intro-indicators"/);
  assert.match(s, /testID="intro-listen-all"/);
  assert.match(s, /testID="intro-audio-retry"/);
  assert.match(s, /<\/ScrollView>\s*<View style=\{\[styles\.inner, styles\.introFooter\]\}>\s*<Button label=\{resumed \? 'Continue' : 'Start'\}/);
  assert.match(s, /import \{ KeyboardAwareScrollView, ScrollView \} from '@\/src\/components\/Scrollable'/);
  // starting the quiz stops "Listen to all words"
  assert.match(s, /const begin = \(\) => \{\s*stopPlayAll\.current = true;/);
  const art = src('src/components/learning/IntroIllustration.tsx');
  assert.match(art, /useTheme\(\)/);
  assert.doesNotMatch(art, /#[0-9a-f]{6}/i);                 // theme colours only (dark mode, brand palette)
  assert.match(art, /accessibilityElementsHidden/);
});

test('session length, audio state lines and source labels', () => {
  assert.equal(sessionMinutes(0, 0), 1);
  assert.equal(sessionMinutes(9, 3), 5);
  assert.equal(prepLine({}, 0), '');
  assert.equal(prepLine({ a: 'ready', b: 'loading' }, 2), 'Preparing audio… 1 of 2');
  assert.equal(prepLine({ a: 'ready', b: 'ready' }, 2), 'Audio ready for every word.');
  assert.match(prepLine({ a: 'ready', b: 'failed' }, 2), /1 of 2 words ready\. 1 couldn't load; they will use your device's voice\./);
  assert.match(prepLine({ a: 'failed' }, 1), /couldn't be prepared/);
  assert.equal(playingLabel('dictionary', 'uk'), 'UK recording');
  assert.equal(playingLabel('dictionary', 'us'), 'US recording');
  assert.equal(playingLabel('dictionary', null), 'Recording (accent not stated)');   // never guessed
  assert.equal(playingLabel('generated', null), 'Generated voice (American English)');
  assert.equal(playingLabel('device', null), "Your device's voice");
});

test('local audio cache names are stable and keep the extension', () => {
  const a = cacheFileName('/api/media/tts/abc.mp3');
  assert.equal(a, cacheFileName('/api/media/tts/abc.mp3'));
  assert.notEqual(a, cacheFileName('/api/media/tts/abd.mp3'));
  assert.match(a, /^tts-[0-9a-f]{16}\.mp3$/);
  assert.match(cacheFileName('https://x/y.wav?sig=1'), /\.wav$/);
  assert.match(cacheFileName('https://x/y'), /\.mp3$/);
});

test('prefetch runs a few at a time and survives failures', async () => {
  let running = 0; let peak = 0; const done = [];
  await mapLimit([1, 2, 3, 4, 5, 6, 7], 3, async (n) => {
    running += 1; peak = Math.max(peak, running);
    await new Promise((r) => setTimeout(r, 5));
    running -= 1;
    if (n === 4) throw new Error('offline');
    done.push(n);
  });
  assert.equal(peak, 3);
  assert.deepEqual(done.sort(), [1, 2, 3, 5, 6, 7]);
});

test('audio: one lookup per word, failures retried, only generated audio saved to disk', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /\.catch\(\(\) => null\)\s*\.finally\(\(\) => \{\s*if \(audioInflight\.get\(wordId\) === p\) audioInflight\.delete\(wordId\);\s*\}\)/);   // failures not cached; stale promise cannot clear newer forced request
  assert.match(a, /if \(running\) return running;/);
  assert.match(a, /const a = cached \?\? \(await getWordAudio\(wordId\)\);/);
  assert.match(a, /localGeneratedAudio\(a\.tts_url\) \?\? mediaUrl\(a\.tts_url\)/);
  // the only disk writes are generated audio
  assert.equal((a.match(/saveGeneratedAudio\(/g) || []).length, 3);            // definition + prepareWords + after play
  assert.match(a, /saveGeneratedAudio\(a\.tts_url\)/);
  assert.doesNotMatch(a, /saveGeneratedAudio\((recorded|a\.us_url|a\.uk_url|a\.url)\)/);
  assert.match(a, /dictionary recordings are streamed when played and never written to disk/);
  assert.doesNotMatch(a, /\/answer|\/progress|\/sessions|\/events/);            // listening never records progress
});

test('recorder: local recording always, Send only with a provider, once per recording', () => {
  assert.equal(canRecord, canAssess);
  let st = recordingStep('idle', false, false, false);
  assert.deepEqual(st, { canStart: true, canStop: false, canPlay: false, canSend: false, canDelete: false });
  st = recordingStep('recording', false, true, false);
  assert.equal(st.canStop, true); assert.equal(st.canStart, false); assert.equal(st.canSend, false);
  st = recordingStep('recorded', true, false, false);                    // no provider
  assert.equal(st.canPlay, true); assert.equal(st.canSend, false); assert.equal(st.canDelete, true);
  st = recordingStep('recorded', true, true, false);
  assert.equal(st.canSend, true);
  assert.equal(recordingStep('done', true, true, true).canSend, false);  // never twice
  assert.equal(recordingStep('checking', true, true, true).canPlay, false);
  assert.equal(clock(7), '0:07');
  assert.equal(clock(65), '1:05');
  assert.match(UNAVAILABLE_TEXT.speaking_assessment, /record yourself and play it back/);
  assert.match(UNAVAILABLE_TEXT.speaking_assessment, /no score is shown and nothing is sent/);
});

test('speaking screen: Stop never uploads; Send is explicit; recordings cleaned up', () => {
  const s = src('app/speaking/index.tsx');
  const finish = s.slice(s.indexOf('const finish = async () => {'), s.indexOf('/** Explicit, once per recording'));
  assert.doesNotMatch(finish, /send\(|base64\(/);                       // stopping keeps the file local
  assert.match(finish, /setState\('recorded'\)/);
  assert.match(s, /if \(busy\.current \|\| !uri \|\| !assessable \|\| sentRef\.current\) return;/);
  assert.match(s, /testID="speaking-send"/);
  assert.match(s, /testID="speaking-delete"/);
  assert.match(s, /testID="speaking-no-scoring"/);
  assert.match(s, /Recording and playback work on this phone\. Automatic pronunciation scoring is not available yet, so no score is shown and your recording is not sent anywhere\./);
  assert.match(s, /useEffect\(\(\) => \(\) => \{[\s\S]*?discard\(myRecordingRef\.current\);/);   // leaving deletes it
  assert.match(s, /else \{ sentRef\.current = false; setSent\(false\); \}/);   // only an unsent request may be retried
  assert.doesNotMatch(s, /\/answer|\/progress|\/sessions/);
  // the score block exists only for a provider result
  assert.match(s, /\{result \? \(\s*<View style=\{styles\.section\} testID="speaking-result">/);
});
