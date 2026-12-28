import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');

test('Games Hub screen renders featured game, daily challenge, stats, categories, 6 games, history, and roadmap', () => {
  const src = fs.readFileSync(path.join(root, 'app/games/index.tsx'), 'utf8');
  assert.match(src, /testID="games-hub-screen"/);
  assert.match(src, /testID="games-featured-card"/);
  assert.match(src, /testID="games-daily-challenge"/);
  assert.match(src, /testID="games-stats-section"/);
  assert.match(src, /testID="games-catalog"/);
  assert.match(src, /testID="games-history-section"/);
  assert.match(src, /testID="games-roadmap-section"/);
  assert.match(src, /FSRS-6 remains the sole authority/);
});

test('All six playable game components exist and wire completion/pause/reduced-motion', () => {
  const dir = path.join(root, 'src/components/games');
  for (const file of [
    'GameChrome.tsx',
    'MatchCardsGame.tsx',
    'MemoryCardsGame.tsx',
    'SpeedBlitzGame.tsx',
    'WordBuilderGame.tsx',
    'CrosswordGame.tsx',
    'GravityChallengeGame.tsx',
  ]) {
    assert.ok(fs.existsSync(path.join(dir, file)), `missing ${file}`);
  }
  const mem = fs.readFileSync(path.join(dir, 'MemoryCardsGame.tsx'), 'utf8');
  assert.match(mem, /canRevealMemoryCard/);
  assert.match(mem, /isReduceMotionEnabled/);
  const grav = fs.readFileSync(path.join(dir, 'GravityChallengeGame.tsx'), 'utf8');
  assert.match(grav, /isReduceMotionEnabled/);
  assert.match(grav, /clearInterval/);
  const blitz = fs.readFileSync(path.join(dir, 'SpeedBlitzGame.tsx'), 'utf8');
  assert.match(blitz, /Relaxed mode/);
  const cw = fs.readFileSync(path.join(dir, 'CrosswordGame.tsx'), 'utf8');
  assert.match(cw, /direction === 'across'/);
  assert.match(cw, /direction === 'down'/);
});

test('Navigation integrates Games Hub, Play Game, and Raman routes', () => {
  const layout = fs.readFileSync(path.join(root, 'app/_layout.tsx'), 'utf8');
  assert.match(layout, /name="games\/index"/);
  assert.match(layout, /name="games\/play\/\[gameId\]"/);
  assert.match(layout, /name="raman"/);
  const practice = fs.readFileSync(path.join(root, 'app/(tabs)/practice.tsx'), 'utf8');
  assert.match(practice, /testID="practice-open-games"/);
  assert.match(practice, /testID="practice-open-raman"/);
});

test('Games utils enforce memory card anti-exploit lock and formatting helpers', () => {
  const src = fs.readFileSync(path.join(root, 'src/utils/games.ts'), 'utf8');
  assert.match(src, /export function canRevealMemoryCard/);
  assert.match(src, /openCardIds\.length >= maxOpen/);
  assert.match(src, /export function formatDuration/);
  assert.match(src, /export function filterGamesByCategory/);
});
