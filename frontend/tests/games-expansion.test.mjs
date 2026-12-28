import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { OFFLINE_GAME_MIN_WORDS } from '../src/offline/engine.ts';

const root = path.resolve(import.meta.dirname, '..');

test('All 3 expansion games exist, are wired in play/[gameId].tsx, GAME_LABELS, and offline eligibility', () => {
  const play = fs.readFileSync(path.join(root, 'app/games/play/[gameId].tsx'), 'utf8');
  const utils = fs.readFileSync(path.join(root, 'src/utils/games.ts'), 'utf8');
  const rf = fs.readFileSync(path.join(root, 'src/components/games/RapidFireGame.tsx'), 'utf8');
  const gi = fs.readFileSync(path.join(root, 'src/components/games/GuessTheImageGame.tsx'), 'utf8');
  const th = fs.readFileSync(path.join(root, 'src/components/games/DailyTreasureHuntGame.tsx'), 'utf8');

  assert.match(play, /RapidFireGame/);
  assert.match(play, /GuessTheImageGame/);
  assert.match(play, /DailyTreasureHuntGame/);
  assert.match(utils, /rapid_fire:\s*'Rapid Fire'/);
  assert.match(utils, /guess_the_image:\s*'Guess the Image'/);
  assert.match(utils, /daily_treasure_hunt:\s*'Daily Treasure Hunt'/);
  assert.match(rf, /rapid-fire-game/);
  assert.match(gi, /No verified image asset yet/);
  assert.match(th, /daily-treasure-hunt-game/);
  assert.ok(OFFLINE_GAME_MIN_WORDS.rapid_fire >= 3);
  assert.ok(OFFLINE_GAME_MIN_WORDS.guess_the_image >= 3);
  assert.ok(OFFLINE_GAME_MIN_WORDS.daily_treasure_hunt >= 3);
});
