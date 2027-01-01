import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');

test('Personal Vocabulary Home preserves 5-tab saved route and exposes all hub sections', () => {
  const saved = fs.readFileSync(path.join(root, 'app/(tabs)/saved.tsx'), 'utf8');
  for (const needle of ['Overview', 'My Words', 'Collections', 'Tags', 'Discover', '/library/import', '/library/collection/', '/library/word/']) {
    assert.ok(saved.includes(needle), `saved.tsx missing ${needle}`);
  }
  assert.ok(saved.includes('FSRS-6'), 'saved.tsx must state FSRS-6 authority honestly');
});

test('Personal Vocabulary routes are registered and integrate Raman and Games', () => {
  const layout = fs.readFileSync(path.join(root, 'app/_layout.tsx'), 'utf8');
  assert.ok(layout.includes('library/collection/[id]'));
  assert.ok(layout.includes('library/word/[id]'));
  assert.ok(layout.includes('library/import'));

  const col = fs.readFileSync(path.join(root, 'app/library/collection/[id].tsx'), 'utf8');
  assert.ok(col.includes('/games/play/${g.game_id}?collection_id=${col.id}'));
  assert.ok(col.includes('/raman?collection_id=${col.id}'));
  assert.ok(col.includes('/library/collections/${id}/share'));

  const word = fs.readFileSync(path.join(root, 'app/library/word/[id].tsx'), 'utf8');
  assert.ok(word.includes('Canonical Word DNA (Read-Only)'));
  assert.ok(word.includes('Your Personal Notes (Private)'));
  assert.ok(word.includes('entry_id=${entry.id}'));

  const imp = fs.readFileSync(path.join(root, 'app/library/import.tsx'), 'utf8');
  assert.ok(imp.includes('/library/import/preview'));
  assert.ok(imp.includes('/library/import/confirm'));
  assert.ok(imp.includes('/library/export'));

  const play = fs.readFileSync(path.join(root, 'app/games/play/[gameId].tsx'), 'utf8');
  assert.ok(play.includes('/library/collections/${encodeURIComponent(collectionId)}/game'));
});
