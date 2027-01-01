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

test('play screen: app backgrounding auto-pauses; exit abandons unfinished session', () => {
  const p = src('app/games/play/[gameId].tsx');
  assert.match(p, /AppState\.addEventListener\('change'/);
  assert.match(p, /body: \{ action: 'abandon' \}/);
  assert.match(p, /completingRef\.current/);            // completion recorded exactly once
});
