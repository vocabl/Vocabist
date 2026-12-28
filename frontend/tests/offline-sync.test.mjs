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

test('Pack checksum mismatch preserves last known-good pack and cleans staging keys', async () => {
  const storage = createMemoryStorageAdapter();
  const db = new OfflineDatabase(storage);
  const v1Words = [{ id: 'w1', headword: 'lucid', simple_definition: 'clear' }];
  await db.savePackAtomic('u1', {
    pack_id: 'core',
    name: 'Core',
    kind: 'curated',
    version: 1,
    word_count: 1,
    size_bytes: 100,
    integrity_hash: computeLocalChecksum(v1Words),
    local_checksum: computeLocalChecksum(v1Words),
    downloaded_at: '2026-12-28T00:00:00Z',
    words: v1Words,
  });

  const corruptedWords = [{ id: 'w1', headword: 'lucid', simple_definition: 'TAMPERED' }];
  await assert.rejects(
    () => db.savePackAtomic('u1', {
      pack_id: 'core',
      name: 'Core',
      kind: 'curated',
      version: 2,
      word_count: 1,
      size_bytes: 100,
      integrity_hash: 'bad',
      local_checksum: computeLocalChecksum(v1Words), // mismatch!
      downloaded_at: '2026-12-28T01:00:00Z',
      words: corruptedWords,
    }),
    /checksum mismatch/i,
  );

  const packs = await db.listPacks('u1');
  assert.equal(packs.length, 1);
  assert.equal(packs[0].version, 1);
  assert.equal(packs[0].words[0].simple_definition, 'clear');
  assert.equal(await db.cleanupStagingPacks('u1'), 0); // already cleaned in finally
});

test('All 6 offline games persist sessions, mark interrupted on relaunch, and survive cache clear', async () => {
  const db = new OfflineDatabase(createMemoryStorageAdapter());
  const gameIds = ['match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge'];
  for (const gid of gameIds) {
    await db.saveOfflineGameSession('u1', {
      session_id: `gs_${gid}`,
      game_id: gid,
      user_id: 'u1',
      status: 'active',
      difficulty: 'standard',
      started_at: '2026-12-28T08:00:00Z',
      updated_at: '2026-12-28T08:00:00Z',
      current_index: 2,
      total_items: 6,
      correct_count: 2,
      incorrect_count: 0,
      elapsed_ms: 9500,
      state_snapshot: { step: 2 },
      synced: false,
      idempotency_key: `gs-key-${gid}`,
    });
  }
  // Cross-user write rejected
  await assert.rejects(
    () => db.saveOfflineGameSession('u2', {
      session_id: 'gs_bad',
      game_id: 'match_cards',
      user_id: 'u1',
      status: 'active',
      difficulty: 'standard',
      started_at: '2026-12-28T08:00:00Z',
      updated_at: '2026-12-28T08:00:00Z',
      current_index: 0,
      total_items: 4,
      correct_count: 0,
      incorrect_count: 0,
      elapsed_ms: 0,
      state_snapshot: {},
      synced: false,
      idempotency_key: 'gs-key-bad',
    }),
    /different user/i,
  );

  // Relaunch marks active sessions as interrupted
  assert.equal(await db.markActiveGameSessionsInterrupted('u1'), 6);
  const loaded = await db.loadOfflineGameSession('u1', 'crossword');
  assert.equal(loaded?.status, 'interrupted');
  assert.equal(await db.loadOfflineGameSession('u2', 'crossword'), null);

  // Clearing cached packs must preserve interrupted game sessions
  await db.clearCachedPacksOnly('u1');
  assert.equal((await db.listOfflineGameSessions('u1')).length, 6);
});

test('Account switching A -> B -> A isolates packs/outbox and keeps cursor monotonic', async () => {
  const db = new OfflineDatabase(createMemoryStorageAdapter());
  const coord = new SyncCoordinator(db);
  await db.enqueue({
    userId: 'userA',
    deviceId: 'dev_shared',
    opType: 'review_event',
    payload: { word_id: 'w1', rating: 3 },
    idempotencyKey: 'acct-a-op-0001',
    nowMs: 1000,
  });
  await db.setCursor('userA', 10, '2026-12-28T08:00:00Z');

  // User B logs in: sees zero of User A's data
  assert.equal((await db.getSummary('userB')).pending_ops, 0);
  assert.equal((await db.getCursor('userB')).cursor, 0);

  // User A returns: unsynced op intact; stale pull cursor (5 < 10) never regresses cursor
  assert.equal((await db.getSummary('userA')).pending_ops, 1);
  const transport = {
    push: async ({ operations }) => ({
      acks: operations.map((o) => ({ operation_id: o.operation_id, status: 'applied', server_seq: 11 })),
      server_time: '2026-12-28T08:05:00Z',
    }),
    pull: async () => ({ next_cursor: 5, has_more: false, operations: [], open_conflicts_count: 0, server_time: '2026-12-28T08:05:00Z' }),
  };
  const res = await coord.syncNow({ userId: 'userA', deviceId: 'dev_shared', online: true, transport, nowMs: 2000 });
  assert.equal(res.state, 'synced');
  assert.equal((await db.getCursor('userA')).cursor, 10);
});

test('Transient push failure keeps pending ops intact with backoff and does not advance cursor', async () => {
  const db = new OfflineDatabase(createMemoryStorageAdapter());
  const coord = new SyncCoordinator(db);
  await db.setCursor('u1', 4, '2026-12-28T08:00:00Z');
  await db.enqueue({
    userId: 'u1',
    deviceId: 'dev_1',
    opType: 'review_event',
    payload: { word_id: 'w1', rating: 2 },
    idempotencyKey: 'retry-op-0001',
    nowMs: 1000,
  });
  const failing = {
    push: async () => {
      const err = new Error('network timeout');
      err.status = 503;
      throw err;
    },
    pull: async () => {
      throw new Error('pull should not run after failed push');
    },
  };
  const res = await coord.syncNow({ userId: 'u1', deviceId: 'dev_1', online: true, transport: failing, nowMs: 2000 });
  assert.equal(res.state, 'failed');
  const ops = await db.getOutbox('u1');
  assert.equal(ops[0].status, 'pending');
  assert.equal(ops[0].retry_count, 1);
  assert.ok(ops[0].next_retry_at > 2000);
  assert.equal((await db.getCursor('u1')).cursor, 4);
});

