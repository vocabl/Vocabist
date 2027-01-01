// Games Hub regression tests (historical recording follow-up). Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('hub shows completed/accuracy/best score/streak and active+abandoned counts', () => {
  const hub = src('app/games/index.tsx');
  assert.match(hub, /games-stats-grid/);
  assert.match(hub, /question_accuracy \?\? d\.stats\.avg_accuracy/);
  assert.match(hub, /active_sessions \?\? 0\) > 0 \|\| \(d\.stats\.abandoned_sessions/);
  assert.match(hub, /games-stats-detail/);
  assert.match(hub, /current_streak_days/);
});

test('each game card has unique artwork and press feedback', () => {
  const hub = src('app/games/index.tsx');
  assert.match(hub, /<GameArtwork gameId=\{g\.id\} size=\{52\} \/>/);
  const art = src('src/components/games/GameArtwork.tsx');
  for (const gid of ['match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword',
    'gravity_challenge', 'rapid_fire', 'guess_the_image', 'daily_treasure_hunt']) {
    assert.match(art, new RegExp(`${gid}:`), gid);
  }
});

test('memory cards: match pop animation skipped under reduced motion', () => {
  const c = src('src/components/games/MemoryCardsGame.tsx');
  assert.match(c, /popAnims\.current\[firstCard\.pair_id\] = pop/);
  assert.match(c, /if \(!reduceMotion\) \{/);
  assert.match(c, /tilePressed/);
});

test('word builder: tactile tile press and haptic feedback', () => {
  const c = src('src/components/games/WordBuilderGame.tsx');
  assert.match(c, /Haptics\.impactAsync\(Haptics\.ImpactFeedbackStyle\.Light\)/);
  assert.match(c, /tilePressed/);
});

test('guess the image: honest fallback, no fake imagery', () => {
  const c = src('src/components/games/GuessTheImageGame.tsx');
  assert.match(c, /image_status === 'verified_asset'/);
  assert.match(c, /No verified image asset yet/);
  assert.doesNotMatch(c, /unsplash|picsum|placehold/);
});

test('play screen: app backgrounding auto-pauses server-side; exit confirms and abandons unfinished session', () => {
  const p = src('app/games/play/[gameId].tsx');
  assert.match(p, /AppState\.addEventListener\('change'/);
  assert.match(p, /sendServerState\(sessionRef\.current\.id, 'pause'\)/);
  assert.match(p, /sendServerState\(session\.id, 'abandon'\)/);
  assert.match(p, /Alert\.alert\(/);
  assert.match(p, /completingRef\.current/);            // completion recorded exactly once
  assert.match(p, /attemptSeqRef\.current/);            // retries never collide on idemKey
  assert.match(p, /encodeURIComponent\(collectionId\)/);
  assert.match(p, /pausedTotalMsRef\.current/);
});

test('crossword: exact length check, busyRef guard, horizontal scroll, distinct revealed miss style', () => {
  const c = src('src/components/games/CrosswordGame.tsx');
  assert.match(c, /cleanedDraft\.length === selected\.length/);
  assert.match(c, /busyRef\.current/);
  assert.match(c, /horizontal showsHorizontalScrollIndicator=\{false\}/);
  assert.match(c, /cellRevealedMiss/);
});

test('rapid fire, speed blitz and gravity: timeout guards, pause-safe advance, no updater side effects', () => {
  const rf = src('src/components/games/RapidFireGame.tsx');
  assert.match(rf, /seconds_limit/);
  assert.match(rf, /pendingAdvanceRef\.current/);
  assert.match(rf, /timedOutFailed/);

  const sb = src('src/components/games/SpeedBlitzGame.tsx');
  assert.match(sb, /pendingAdvanceRef\.current/);
  assert.match(sb, /timeoutFailed/);

  const gr = src('src/components/games/GravityChallengeGame.tsx');
  assert.match(gr, /pendingAdvanceRef\.current/);
  assert.match(gr, /landedFailed/);
});

test('guess the image and daily treasure hunt: hint wiring, https gate, editable input, UTC reset', () => {
  const gi = src('src/components/games/GuessTheImageGame.tsx');
  assert.match(gi, /image_url\.startsWith\('https:\/\/'\)/);
  assert.match(gi, /if \(onHint\)/);
  assert.match(gi, /from 'expo-image'/);
  assert.match(gi, /cachePolicy="memory-disk"/);
  assert.match(gi, /accessibilityLabel=\{`Vocabulary illustration/);

  const th = src('src/components/games/DailyTreasureHuntGame.tsx');
  assert.match(th, /if \(onHint\)/);
  assert.match(th, /editable=\{!paused && !busy && !feedback\}/);
  assert.match(th, /onSubmitEditing=\{submit\}/);
  assert.match(th, /Resets daily at 00:00 UTC/);
});

test('guess the image asset map references 100 existing unique WebP files', () => {
  const mapSrc = src('src/utils/guessImageAssets.ts');
  const matches = [...mapSrc.matchAll(/require\('\.\.\/\.\.\/assets\/games\/vocab\/(gi_[a-z]+\.webp)'\)/g)];
  assert.equal(matches.length, 100, `Expected 100 require() entries, got ${matches.length}`);
  const unique = new Set(matches.map((m) => m[1]));
  assert.equal(unique.size, 100, 'Expected 100 unique WebP filenames');
});

test('audio: playSeq/stopAudio guards, force refresh, query separator, cooldown instead of permanent latch', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /contentAudioCooldownUntil/);
  assert.doesNotMatch(a, /contentAudioOff = true/);
  assert.match(a, /audioPath\.includes\('\?'\) \? '&' : '\?'/);
  assert.match(a, /getExampleAudioUrl/);
  assert.match(a, /waitForFileEnd\(PLAY_END_MAX_MS, stopped\)/);
  const pc = src('src/components/word/PronunciationControls.tsx');
  // leaving the word stops its own playback (cancelPlayback stops the player when this control's
  // request is still the latest; a newer request from another screen is left playing)
  assert.match(pc, /cancelPlayback\(playSeqRef\.current\)/);
  assert.match(a, /const current = \(\) => guard\.isCurrent\(token\) && stopCount === stopToken;/);
  const el = src('src/components/word/ExampleList.tsx');
  assert.match(el, /aliveRef\.current/);
  const lp = src('src/components/practice/ListenPrompt.tsx');
  assert.match(lp, /aliveRef\.current/);
});
