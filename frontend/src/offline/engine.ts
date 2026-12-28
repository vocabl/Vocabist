import type {
  OfflineOpType,
  OfflinePack,
  OfflineStorageSummary,
  OfflineWordRecord,
  OutboxOperation,
  StorageAdapter,
  SyncConflictRecord,
  SyncState,
  SyncTransport,
} from './types.ts';

export const SYNC_BATCH_SIZE = 50;
export const MAX_OUTBOX_RETRIES = 6;

const OFF_PREFIX = 'vocabist_offline_v1';

/** In-memory adapter for unit tests (never used as production fallback). */
export function createMemoryStorageAdapter(): StorageAdapter {
  const map = new Map<string, string>();
  return {
    getItem: async (k) => map.get(k) ?? null,
    setItem: async (k, v) => { map.set(k, v); },
    removeItem: async (k) => { map.delete(k); },
  };
}

function userKey(userId: string, bucket: string): string {
  const safeUser = String(userId || '').replace(/[^A-Za-z0-9_-]/g, '_');
  return `${OFF_PREFIX}:${safeUser}:${bucket}`;
}

async function readJson<T>(storage: StorageAdapter, key: string, fallback: T): Promise<T> {
  try {
    const raw = await storage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

/** Deterministic non-crypto checksum for fast cross-runtime pack integrity verification. */
export function computeLocalChecksum(words: OfflineWordRecord[]): string {
  const str = JSON.stringify(words.map((w) => [w.id, w.headword, w.simple_definition ?? '']).sort());
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return `fnv1a_${(h >>> 0).toString(16).padStart(8, '0')}`;
}

export function backoffDelayMs(retryCount: number, rand = Math.random()): number {
  const base = Math.min(60_000, 1000 * Math.pow(2, Math.max(0, retryCount)));
  const jitter = Math.floor(rand * 500);
  return base + jitter;
}

/**
 * User-scoped, partitioned offline database (packs, outbox, sync cursor, conflicts).
 * Strictly isolates data per `user_id` so switching accounts never leaks or uploads
 * another user's pending operations.
 */
export class OfflineDatabase {
  private readonly storage: StorageAdapter;
  private activeSessions = new Set<string>();

  constructor(storage: StorageAdapter) {
    this.storage = storage;
  }

  // --- Pack Management (atomic replace preserves last known good pack) ---
  async listPacks(userId: string): Promise<OfflinePack[]> {
    return readJson<OfflinePack[]>(this.storage, userKey(userId, 'packs'), []);
  }

  async savePackAtomic(userId: string, pack: OfflinePack): Promise<OfflinePack> {
    if (!pack.pack_id || !Array.isArray(pack.words)) {
      throw new Error('Invalid offline pack payload');
    }
    const stagingKey = userKey(userId, `pack_tmp_${pack.pack_id}`);
    await this.trackStagingKey(userId, stagingKey);
    try {
      await this.storage.setItem(stagingKey, JSON.stringify(pack));
      const verified = await readJson<OfflinePack | null>(this.storage, stagingKey, null);
      if (!verified || verified.word_count !== pack.words.length) {
        throw new Error('Offline pack integrity verification failed');
      }
      if (verified.local_checksum && computeLocalChecksum(verified.words) !== verified.local_checksum) {
        throw new Error('Offline pack checksum mismatch');
      }
      const existing = await this.listPacks(userId);
      const next = [...existing.filter((p) => p.pack_id !== pack.pack_id), verified];
      await this.storage.setItem(userKey(userId, 'packs'), JSON.stringify(next));
      return verified;
    } finally {
      await this.storage.removeItem(stagingKey);
      await this.untrackStagingKey(userId, stagingKey);
    }
  }

  private async trackStagingKey(userId: string, key: string): Promise<void> {
    const keys = await readJson<string[]>(this.storage, userKey(userId, 'staging_keys'), []);
    if (!keys.includes(key)) {
      keys.push(key);
      await this.storage.setItem(userKey(userId, 'staging_keys'), JSON.stringify(keys));
    }
  }

  private async untrackStagingKey(userId: string, key: string): Promise<void> {
    const keys = await readJson<string[]>(this.storage, userKey(userId, 'staging_keys'), []);
    const next = keys.filter((k) => k !== key);
    if (next.length !== keys.length) {
      await this.storage.setItem(userKey(userId, 'staging_keys'), JSON.stringify(next));
    }
  }

  /** Remove orphaned staging keys left by interrupted downloads or process termination. */
  async cleanupStagingPacks(userId: string): Promise<number> {
    const keys = await readJson<string[]>(this.storage, userKey(userId, 'staging_keys'), []);
    for (const k of keys) {
      await this.storage.removeItem(k);
    }
    await this.storage.removeItem(userKey(userId, 'staging_keys'));
    return keys.length;
  }

  markPackActive(packId: string): void {
    this.activeSessions.add(packId);
  }

  releasePack(packId: string): void {
    this.activeSessions.delete(packId);
  }

  async removePack(userId: string, packId: string): Promise<{ removed: boolean; reason?: string }> {
    if (this.activeSessions.has(packId)) {
      return { removed: false, reason: 'pack_in_use_by_active_session' };
    }
    const existing = await this.listPacks(userId);
    const next = existing.filter((p) => p.pack_id !== packId);
    await this.storage.setItem(userKey(userId, 'packs'), JSON.stringify(next));
    return { removed: next.length !== existing.length };
  }

  async getDownloadedWords(userId: string): Promise<OfflineWordRecord[]> {
    const packs = await this.listPacks(userId);
    const byId = new Map<string, OfflineWordRecord>();
    for (const p of packs) {
      for (const w of p.words) {
        if (w.id && !byId.has(w.id)) byId.set(w.id, w);
      }
    }
    return Array.from(byId.values());
  }

  // --- Offline Game Session Persistence & Recovery (all 6 games) ---
  async listOfflineGameSessions(userId: string): Promise<import('./types.ts').OfflineGameSession[]> {
    return readJson<import('./types.ts').OfflineGameSession[]>(
      this.storage,
      userKey(userId, 'game_sessions'),
      [],
    );
  }

  async loadOfflineGameSession(
    userId: string,
    gameId: string,
  ): Promise<import('./types.ts').OfflineGameSession | null> {
    const sessions = await this.listOfflineGameSessions(userId);
    return sessions.find((s) => s.game_id === gameId && s.user_id === userId) ?? null;
  }

  async saveOfflineGameSession(
    userId: string,
    session: import('./types.ts').OfflineGameSession,
  ): Promise<import('./types.ts').OfflineGameSession> {
    if (session.user_id !== userId) {
      throw new Error('Cannot persist game session for a different user');
    }
    const sessions = await this.listOfflineGameSessions(userId);
    const next = [
      ...sessions.filter((s) => s.game_id !== session.game_id),
      { ...session, updated_at: new Date().toISOString() },
    ];
    await this.storage.setItem(userKey(userId, 'game_sessions'), JSON.stringify(next));
    return next[next.length - 1];
  }

  /** On app relaunch, convert any still-'active' sessions into 'interrupted' for honest recovery UI. */
  async markActiveGameSessionsInterrupted(userId: string): Promise<number> {
    const sessions = await this.listOfflineGameSessions(userId);
    let changed = 0;
    for (const s of sessions) {
      if (s.user_id === userId && s.status === 'active') {
        s.status = 'interrupted';
        s.updated_at = new Date().toISOString();
        changed += 1;
      }
    }
    if (changed > 0) {
      await this.storage.setItem(userKey(userId, 'game_sessions'), JSON.stringify(sessions));
    }
    return changed;
  }

  async clearOfflineGameSession(userId: string, gameId: string): Promise<void> {
    const sessions = await this.listOfflineGameSessions(userId);
    const next = sessions.filter((s) => s.game_id !== gameId);
    await this.storage.setItem(userKey(userId, 'game_sessions'), JSON.stringify(next));
  }

  // --- Durable Operation Outbox ---
  async getOutbox(userId: string): Promise<OutboxOperation[]> {
    return readJson<OutboxOperation[]>(this.storage, userKey(userId, 'outbox'), []);
  }

  private async setOutbox(userId: string, ops: OutboxOperation[]): Promise<void> {
    await this.storage.setItem(userKey(userId, 'outbox'), JSON.stringify(ops));
  }

  async enqueue(params: {
    userId: string;
    deviceId: string;
    opType: OfflineOpType;
    entityId?: string | null;
    payload: Record<string, unknown>;
    idempotencyKey?: string;
    baseUpdatedAt?: string | null;
    nowMs?: number;
  }): Promise<OutboxOperation> {
    const now = params.nowMs ?? Date.now();
    const ops = await this.getOutbox(params.userId);
    const nextSeq = ops.reduce((m, o) => Math.max(m, o.local_seq), 0) + 1;
    const opId = `op_${params.deviceId.slice(-6)}_${nextSeq}_${now}`;
    const idem = params.idempotencyKey || `idem_${params.userId}_${params.opType}_${nextSeq}_${now}`;

    // Deterministic deduplication on idempotency_key
    const dup = ops.find((o) => o.idempotency_key === idem);
    if (dup) return dup;

    const record: OutboxOperation = {
      operation_id: opId,
      idempotency_key: idem,
      user_id: params.userId,
      device_id: params.deviceId,
      op_type: params.opType,
      entity_id: params.entityId ?? null,
      payload_version: 1,
      local_seq: nextSeq,
      payload: params.payload,
      base_updated_at: params.baseUpdatedAt ?? null,
      client_ts: new Date(now).toISOString(),
      retry_count: 0,
      next_retry_at: now,
      status: 'pending',
      error_category: null,
      last_error: null,
      server_seq: null,
    };
    ops.push(record);
    await this.setOutbox(params.userId, ops);
    return record;
  }

  async retryFailed(userId: string, nowMs = Date.now()): Promise<number> {
    const ops = await this.getOutbox(userId);
    let reset = 0;
    for (const op of ops) {
      if (op.status === 'failed_permanent' || op.status === 'auth_required') {
        op.status = 'pending';
        op.retry_count = 0;
        op.next_retry_at = nowMs;
        op.error_category = null;
        reset += 1;
      }
    }
    await this.setOutbox(userId, ops);
    return reset;
  }

  // --- Conflicts & Cursor ---
  async getConflicts(userId: string): Promise<SyncConflictRecord[]> {
    return readJson<SyncConflictRecord[]>(this.storage, userKey(userId, 'conflicts'), []);
  }

  async saveConflicts(userId: string, conflicts: SyncConflictRecord[]): Promise<void> {
    await this.storage.setItem(userKey(userId, 'conflicts'), JSON.stringify(conflicts));
  }

  async getCursor(userId: string): Promise<{ cursor: number; lastSyncAt: string | null }> {
    return readJson(this.storage, userKey(userId, 'cursor'), { cursor: 0, lastSyncAt: null });
  }

  async setCursor(userId: string, cursor: number, lastSyncAt: string): Promise<void> {
    await this.storage.setItem(userKey(userId, 'cursor'), JSON.stringify({ cursor, lastSyncAt }));
  }

  async getSummary(userId: string): Promise<OfflineStorageSummary> {
    const [packs, ops, conflicts, cur] = await Promise.all([
      this.listPacks(userId),
      this.getOutbox(userId),
      this.getConflicts(userId),
      this.getCursor(userId),
    ]);
    const estimatedBytes = packs.reduce((s, p) => s + (p.size_bytes || 0), 0);
    const totalWords = packs.reduce((s, p) => s + p.word_count, 0);
    return {
      user_id: userId,
      pack_count: packs.length,
      total_words: totalWords,
      estimated_bytes: estimatedBytes,
      pending_ops: ops.filter((o) => o.status === 'pending' || o.status === 'syncing').length,
      failed_ops: ops.filter((o) => o.status === 'failed_permanent' || o.status === 'auth_required').length,
      open_conflicts: conflicts.filter((c) => c.status === 'open').length,
      last_sync_at: cur.lastSyncAt,
      last_cursor: cur.cursor,
    };
  }

  async clearCachedPacksOnly(userId: string): Promise<void> {
    // NEVER deletes pending user-generated operations!
    await this.storage.removeItem(userKey(userId, 'packs'));
  }

  async saveOutboxRaw(userId: string, ops: OutboxOperation[]): Promise<void> {
    await this.setOutbox(userId, ops);
  }
}

/**
 * Single-flight SyncCoordinator: prevents overlapping sync runs, enforces user ownership,
 * applies exponential backoff + jitter, and never claims "synced" while ops remain pending.
 */
export class SyncCoordinator {
  private readonly db: OfflineDatabase;
  private running = false;
  private state: SyncState = 'offline';

  constructor(db: OfflineDatabase) {
    this.db = db;
  }

  getState(): SyncState {
    return this.state;
  }

  async syncNow(params: {
    userId: string;
    deviceId: string;
    online: boolean;
    transport: SyncTransport;
    nowMs?: number;
  }): Promise<{ state: SyncState; pushed: number; pulled: number; conflicts: number; skipped?: string }> {
    if (!params.online) {
      this.state = 'offline';
      return { state: 'offline', pushed: 0, pulled: 0, conflicts: 0, skipped: 'offline' };
    }
    if (this.running) {
      return { state: this.state, pushed: 0, pulled: 0, conflicts: 0, skipped: 'already_syncing' };
    }

    const now = params.nowMs ?? Date.now();
    this.running = true;
    this.state = 'syncing';
    let pushed = 0;
    let pulled = 0;
    let conflictCount = 0;

    try {
      const ops = await this.db.getOutbox(params.userId);
      // Strictly filter by authenticated user_id (never upload another account's ops!)
      const ready = ops
        .filter((o) => o.user_id === params.userId && o.status === 'pending' && o.next_retry_at <= now)
        .sort((a, b) => a.local_seq - b.local_seq)
        .slice(0, SYNC_BATCH_SIZE);

      if (ready.length > 0) {
        try {
          const res = await params.transport.push({
            device_id: params.deviceId,
            operations: ready.map((o) => ({
              operation_id: o.operation_id,
              idempotency_key: o.idempotency_key,
              op_type: o.op_type,
              entity_id: o.entity_id,
              payload_version: o.payload_version,
              client_ts: o.client_ts,
              base_updated_at: o.base_updated_at,
              payload: o.payload,
            })),
          });
          const ackMap = new Map(res.acks.map((a) => [a.operation_id, a]));
          for (const op of ops) {
            const ack = ackMap.get(op.operation_id);
            if (!ack) continue;
            if (ack.status === 'applied' || ack.status === 'duplicate') {
              op.status = ack.status === 'duplicate' ? 'duplicate' : 'applied';
              op.server_seq = ack.server_seq ?? null;
              op.error_category = null;
              op.last_error = null;
              pushed += 1;
            } else if (ack.status === 'conflict') {
              op.status = 'conflict';
              op.error_category = 'conflict';
              op.last_error = ack.error ?? 'conflict';
              conflictCount += 1;
            } else {
              op.status = 'failed_permanent';
              op.error_category = 'permanent';
              op.last_error = ack.error ?? 'rejected';
            }
          }
          if (res.conflicts && res.conflicts.length > 0) {
            const curConflicts = await this.db.getConflicts(params.userId);
            await this.db.saveConflicts(params.userId, [...res.conflicts, ...curConflicts]);
          }
          await this.db.saveOutboxRaw(params.userId, ops);
        } catch (err: unknown) {
          const status = (err as { status?: number })?.status;
          for (const op of ready) {
            if (status === 401 || status === 403) {
              op.status = 'auth_required';
              op.error_category = 'auth';
              op.last_error = 'Authentication required';
            } else {
              op.retry_count += 1;
              if (op.retry_count >= MAX_OUTBOX_RETRIES) {
                op.status = 'failed_permanent';
                op.error_category = 'permanent';
              } else {
                op.status = 'pending';
                op.error_category = 'transient';
                op.next_retry_at = now + backoffDelayMs(op.retry_count, 0.25);
              }
              op.last_error = err instanceof Error ? err.message : 'sync_push_failed';
            }
          }
          await this.db.saveOutboxRaw(params.userId, ops);
          this.state = status === 401 || status === 403 ? 'auth_required' : 'failed';
          return { state: this.state, pushed, pulled, conflicts: conflictCount };
        }
      }

      // Incremental cursor pull (never regress cursor on stale response)
      const { cursor } = await this.db.getCursor(params.userId);
      const pullRes = await params.transport.pull({ device_id: params.deviceId, cursor, limit: SYNC_BATCH_SIZE });
      pulled = pullRes.operations.length;
      const nextCursor = Math.max(cursor, Number(pullRes.next_cursor || 0));
      await this.db.setCursor(params.userId, nextCursor, pullRes.server_time);

      const summary = await this.db.getSummary(params.userId);
      if (summary.open_conflicts > 0 || summary.failed_ops > 0) {
        this.state = 'requires_attention';
      } else if (summary.pending_ops > 0) {
        this.state = 'pending';
      } else {
        this.state = 'synced';
      }
      return { state: this.state, pushed, pulled, conflicts: conflictCount };
    } finally {
      this.running = false;
    }
  }
}

/** Honest deterministic offline Raman explanation using downloaded Word DNA (never fakes live AI). */
export function buildOfflineRamanReply(word: OfflineWordRecord | null, question: string): {
  source: 'offline_deterministic';
  is_live_ai: false;
  provenance_label: string;
  reply: string;
} {
  if (!word) {
    return {
      source: 'offline_deterministic',
      is_live_ai: false,
      provenance_label: 'Offline mode · No live AI',
      reply: `You are offline and this word is not in your downloaded packs yet. Reconnect to ask live Raman about "${question.slice(0, 60)}".`,
    };
  }
  const lines = [
    `${word.headword}${word.part_of_speech ? ` (${word.part_of_speech})` : ''}${word.ipa ? ` · ${word.ipa}` : ''}`,
  ];
  if (word.simple_definition) lines.push(`Definition: ${word.simple_definition}`);
  if (word.synonyms?.length) lines.push(`Synonyms: ${word.synonyms.slice(0, 5).join(', ')}`);
  if (word.example_sentences?.length) lines.push(`Example: ${word.example_sentences[0]}`);
  if (word.personal_notes) lines.push(`Your private note (not verified Word DNA): ${word.personal_notes}`);
  lines.push('Note: Offline deterministic summary from downloaded content — live AI is unavailable while offline.');
  return {
    source: 'offline_deterministic',
    is_live_ai: false,
    provenance_label: 'Offline downloaded Word DNA · Deterministic',
    reply: lines.join('\n'),
  };
}

export const OFFLINE_GAME_MIN_WORDS: Record<string, number> = {
  match_cards: 4,
  memory_cards: 4,
  speed_blitz: 4,
  word_builder: 3,
  crossword: 3,
  gravity_challenge: 4,
  rapid_fire: 4,
  guess_the_image: 4,
  daily_treasure_hunt: 3,
};

export function checkOfflineGameEligibility(words: OfflineWordRecord[], gameId: string): {
  ready: boolean;
  eligible: OfflineWordRecord[];
  min_required: number;
} {
  const min = OFFLINE_GAME_MIN_WORDS[gameId] ?? 4;
  const eligible = words.filter((w) => Boolean(w.headword && w.simple_definition));
  return { ready: eligible.length >= min, eligible, min_required: min };
}
