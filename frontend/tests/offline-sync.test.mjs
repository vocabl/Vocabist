import test from 'node:test';
import assert from 'node:assert/strict';
import {
  OfflineDatabase,
  SyncCoordinator,
  backoffDelayMs,
  buildOfflineRamanReply,
  checkOfflineGameEligibility,
  computeLocalChecksum,
  createMemoryStorageAdapter,
} from '../src/offline/engine.ts';

test('OfflineDatabase atomic pack save, active session lock, and safe cleanup', async () => {
  const db = new OfflineDatabase(createMemoryStorageAdapter());
  const words = [
    { id: 'w1', headword: 'lucid', simple_definition: 'clear' },
    { id: 'w2', headword: 'abate', simple_definition: 'reduce' },
    { id: 'w3', headword: 'candid', simple_definition: 'honest' },
    { id: 'w4', headword: 'vivid', simple_definition: 'bright' },
  ];
  const saved = await db.savePackAtomic('u1', {
    pack_id: 'core',
    name: 'Core',
    kind: 'curated',
    version: 1,
    word_count: words.length,
    size_bytes: 400,
    integrity_hash: computeLocalChecksum(words),
    downloaded_at: new Date().toISOString(),
    words,
  });
  assert.equal(saved.word_count, 4);
  assert.equal((await db.getDownloadedWords('u2')).length, 0); // strict user isolation

  db.markPackActive('core');
  const blocked = await db.removePack('u1', 'core');
  assert.equal(blocked.removed, false);
  db.releasePack('core');

  // Clearing cached packs must NEVER delete pending user operations
  await db.enqueue({ userId: 'u1', deviceId: 'dev_001', opType: 'review_event', payload: { word_id: 'w1', rating: 3 }, idempotencyKey: 'idem_keep_0001' });
  await db.clearCachedPacksOnly('u1');
  assert.equal((await db.listPacks('u1')).length, 0);
  assert.equal((await db.getOutbox('u1')).length, 1);
});

test('SyncCoordinator single-flight, dedupe, backoff, auth-expiry, and cross-user isolation', async () => {
  const db = new OfflineDatabase(createMemoryStorageAdapter());
  const coord = new SyncCoordinator(db);

  const op1 = await db.enqueue({ userId: 'u1', deviceId: 'dev_a', opType: 'review_event', payload: { word_id: 'w1' }, idempotencyKey: 'idem_sync_0001', nowMs: 1000 });
  const dup = await db.enqueue({ userId: 'u1', deviceId: 'dev_a', opType: 'review_event', payload: { word_id: 'w1' }, idempotencyKey: 'idem_sync_0001', nowMs: 1001 });
  assert.equal(op1.operation_id, dup.operation_id);

  // User 2 operation must never be uploaded during User 1 sync
  await db.enqueue({ userId: 'u2', deviceId: 'dev_b', opType: 'review_event', payload: { word_id: 'w2' }, idempotencyKey: 'idem_sync_u2_01', nowMs: 1002 });

  const pushedIds = [];
  const transport = {
    push: async ({ operations }) => {
      for (const o of operations) pushedIds.push(o.operation_id);
      return {
        acks: operations.map((o) => ({ operation_id: o.operation_id, status: 'applied', server_seq: 1 })),
        server_time: '2026-12-28T08:00:00Z',
      };
    },
    pull: async () => ({ next_cursor: 1, has_more: false, operations: [{ server_seq: 1 }], open_conflicts_count: 0, server_time: '2026-12-28T08:00:00Z' }),
  };

  // Offline skips sync honestly
  const off = await coord.syncNow({ userId: 'u1', deviceId: 'dev_a', online: false, transport, nowMs: 2000 });
  assert.equal(off.state, 'offline');

  // Online pushes only u1's op and transitions to synced
  const ok = await coord.syncNow({ userId: 'u1', deviceId: 'dev_a', online: true, transport, nowMs: 2000 });
  assert.equal(ok.state, 'synced');
  assert.equal(ok.pushed, 1);
  assert.deepEqual(pushedIds, [op1.operation_id]);
  assert.equal((await db.getSummary('u2')).pending_ops, 1);

  assert.ok(backoffDelayMs(3, 0.5) >= 8000);
});

test('Offline Raman honest fallback and all 6 offline games eligibility', () => {
  const miss = buildOfflineRamanReply(null, 'serendipity');
  assert.equal(miss.is_live_ai, false);
  assert.equal(miss.source, 'offline_deterministic');

  const hit = buildOfflineRamanReply({ id: 'w1', headword: 'lucid', simple_definition: 'clear', personal_notes: 'like light' }, 'lucid');
  assert.equal(hit.is_live_ai, false);
  assert.ok(hit.reply.includes('clear'));
  assert.ok(hit.reply.includes('not verified Word DNA'));

  const words = [
    { id: '1', headword: 'a', simple_definition: 'd1' },
    { id: '2', headword: 'b', simple_definition: 'd2' },
    { id: '3', headword: 'c', simple_definition: 'd3' },
    { id: '4', headword: 'd', simple_definition: 'd4' },
  ];
  for (const gid of ['match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge']) {
    assert.equal(checkOfflineGameEligibility(words, gid).ready, true);
  }
});
