// Regression tests for Historical Video 3 feature-wide learning QA fixes.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('1. speaking/index.tsx handles unmount stopAudio, async mounted guards, audio-mode restore, and playback error', () => {
  const s = src('app/speaking/index.tsx');
  assert.match(s, /const mountedRef = useRef\(true\)/);
  assert.match(s, /mountedRef\.current = false;[\s\S]{0,120}stopAudio\(\)/);
  assert.match(s, /catch \{[\s\S]{0,120}setAudioModeAsync\(\{ allowsRecording: false \}\)/);
  assert.match(s, /const playMine = async \(\) => \{[\s\S]{0,100}stopAudio\(\)/);
  assert.match(s, /src === 'none'/);
  assert.match(s, /type PlaySource/);
});

test('2. listening/[id].tsx guards halt/unmount race, double-tap overlap, live speed ref, and error/retry', () => {
  const l = src('app/listening/[id].tsx');
  assert.match(l, /<ListeningContent key=\{String\(id \?\? ''\)\}/);
  assert.match(l, /const playSeqRef = useRef\(0\)/);
  assert.match(l, /const slowRef = useRef\(slow\)/);
  assert.match(l, /loadingTurns/);
  assert.match(l, /slowRef\.current/);
  assert.match(l, /q\.isError/);
  assert.match(l, /No audio transcript is available/);
});

test('3. drills/[id].tsx and scenarios/[id].tsx handle route keying, errors, playback end, and reply race', () => {
  const d = src('app/drills/[id].tsx');
  assert.match(d, /<DrillContent key=\{String\(id \?\? ''\)\}/);
  assert.match(d, /playContentText\(`\/drills\/\$\{id\}\/audio\?part=\$\{part\}`, d\.parts\[part\], d\.audio\.available, slow, true\)/);
  assert.match(d, /q\.isError/);

  const sc = src('app/scenarios/[id].tsx');
  assert.match(sc, /<ScenarioContent key=\{String\(id \?\? ''\)\}/);
  assert.match(sc, /useEffect\(\(\) => \{ repliesRef\.current = replies; \}, \[replies\]\)/);
  assert.match(sc, /\(repliesRef\.current\[i\] \?\? ''\)\.trim\(\) !== text/);
  assert.match(sc, /r\.ai \? 'A natural reply' : 'Example answer \(not personalised feedback\)'/);
  assert.match(sc, /only basic checks ran\./);
  assert.match(sc, /q\.isError/);
});

test('4. comparisons/[id].tsx uses grammar feedback copy, resets by route id, and exposes Retry', () => {
  const c = src('app/comparisons/[id].tsx');
  assert.match(c, /<ComparisonContent key=\{String\(id \?\? ''\)\}/);
  assert.match(c, /comparisonSummary\(result\)/);
  assert.doesNotMatch(c, /checkSummary/);
  assert.match(c, /q\.isError/);
});

test('5. learning paths enforce error/retry, paused-stage gating, and Stop confirmation dialog', () => {
  const idx = src('app/paths/index.tsx');
  assert.match(idx, /if \(q\.isError\)/);
  assert.match(idx, /testID="paths-error"/);

  const det = src('app/paths/[id].tsx');
  assert.match(det, /if \(q\.isError\)/);
  assert.match(det, /const open = !off && s\.href && p\.status === 'active'/);
  assert.match(det, /Alert\.alert\([\s\S]{0,120}Stop this path\?/);
});

test('6. exams list has Retry and locked exams hide Set as my exam goal and word list', () => {
  assert.match(src('app/exams.tsx'), /testID="exams-retry"/);
  const det = src('app/exam/[slug].tsx');
  assert.match(det, /!d\.is_active && !d\.locked/);
  assert.match(det, /d\.locked && d\.words\.length === 0/);
  assert.match(det, /testID="exam-words-locked"/);
});

test('7. TranslatePanel aborts stale requests, keeps partial results, and supports Cancel', () => {
  const tp = src('src/components/TranslatePanel.tsx');
  assert.match(tp, /reqSeqRef/);
  assert.match(tp, /abortRef\.current\?\.abort\(\)/);
  assert.match(tp, /Promise\.allSettled/);
  assert.match(tp, /testID="translate-cancel"/);
});

test('8. Learn From Anything, Library CSV export, Capture Words, and Reader lookup sheet fixes', () => {
  assert.match(src('app/import.tsx'), /file\.size > 8 \* 1024 \* 1024/);

  const lib = src('app/library/import.tsx');
  assert.match(lib, /fetch\(`\$\{API\}\/library\/export`/);
  assert.match(lib, /res\.text\(\)/);
  assert.match(lib, /setPreview\(null\)/);
  assert.match(lib, /disabled=\{busy \|\| !content\.trim\(\)\}/);
  assert.match(lib, /disabled=\{busy \|\| selected\.size === 0\}/);

  const vc = src('app/visual-capture.tsx');
  assert.match(vc, /testID="visual-extract-error"/);
  assert.match(vc, /testID="visual-extract-retry"/);
  assert.match(vc, /testID="visual-extract-cancel"/);
  assert.match(vc, /Could not read image data/);
  assert.match(vc, /Images are never stored or logged\./);
  assert.match(vc, /resizeMode="contain"/);
  assert.match(vc, /rejected\?: number/);

  const rd = src('app/read/[id].tsx');
  assert.match(rd, /<ScrollView showsVerticalScrollIndicator=\{false\}/);
  assert.match(rd, /testID="reader-sheet-close"/);
});
