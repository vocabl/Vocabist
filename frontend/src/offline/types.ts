export type SyncState =
  | 'offline'
  | 'online'
  | 'syncing'
  | 'synced'
  | 'pending'
  | 'failed'
  | 'requires_attention'
  | 'auth_required'
  | 'downloading';

export type OfflineOpType =
  | 'review_event'
  | 'game_attempt'
  | 'personal_vocab_upsert'
  | 'personal_vocab_delete'
  | 'collection_upsert'
  | 'collection_item_add'
  | 'collection_item_remove'
  | 'tag_upsert'
  | 'tag_assign'
  | 'tag_remove'
  | 'raman_feedback';

export type OutboxStatus = 'pending' | 'syncing' | 'applied' | 'duplicate' | 'conflict' | 'failed_permanent' | 'auth_required';

export type OfflineWordRecord = {
  id: string;
  headword: string;
  simple_definition?: string | null;
  ipa?: string | null;
  pronunciation?: string | null;
  part_of_speech?: string | null;
  cefr?: string | null;
  synonyms?: string[];
  antonyms?: string[];
  collocations?: string[];
  example_sentences?: string[];
  exam_tags?: string[];
  provenance?: string;
  review_status?: string;
  audio_url?: string | null;
  personal_entry_id?: string | null;
  personal_notes?: string | null;
  personal_meaning?: string | null;
  personal_example?: string | null;
  mnemonic?: string | null;
};

export type OfflinePack = {
  pack_id: string;
  name: string;
  kind: 'curated' | 'personal_collection' | 'exam';
  version: number;
  word_count: number;
  size_bytes: number;
  integrity_hash: string;
  local_checksum?: string;
  downloaded_at: string;
  words: OfflineWordRecord[];
};

export type OfflineGameSessionStatus =
  | 'active'
  | 'paused'
  | 'interrupted'
  | 'completed'
  | 'abandoned';

export type OfflineGameSession = {
  session_id: string;
  game_id: string;
  user_id: string;
  status: OfflineGameSessionStatus;
  difficulty: string;
  started_at: string;
  updated_at: string;
  completed_at?: string | null;
  current_index: number;
  total_items: number;
  correct_count: number;
  incorrect_count: number;
  elapsed_ms: number;
  state_snapshot: Record<string, unknown>;
  synced: boolean;
  idempotency_key: string;
};

export type OutboxOperation = {
  operation_id: string;
  idempotency_key: string;
  user_id: string;
  device_id: string;
  op_type: OfflineOpType;
  entity_id?: string | null;
  payload_version: number;
  local_seq: number;
  payload: Record<string, unknown>;
  base_updated_at?: string | null;
  client_ts: string;
  retry_count: number;
  next_retry_at: number;
  status: OutboxStatus;
  error_category?: 'transient' | 'permanent' | 'auth' | 'conflict' | null;
  last_error?: string | null;
  server_seq?: number | null;
};

export type SyncConflictRecord = {
  id: string;
  entity_type: string;
  entity_id: string;
  operation_id: string;
  device_id: string;
  reason: string;
  local_payload: Record<string, unknown>;
  server_payload: Record<string, unknown>;
  status: 'open' | 'resolved_server' | 'resolved_local' | 'resolved_merged';
  created_at: string;
  resolved_at?: string | null;
};

export type OfflineStorageSummary = {
  user_id: string;
  pack_count: number;
  total_words: number;
  estimated_bytes: number;
  pending_ops: number;
  failed_ops: number;
  open_conflicts: number;
  last_sync_at: string | null;
  last_cursor: number;
};

export type SyncTransport = {
  push: (body: { device_id: string; operations: Record<string, unknown>[] }) => Promise<{
    acks: { operation_id: string; idempotency_key?: string; status: string; server_seq?: number; error?: string; conflict_id?: string }[];
    conflicts?: SyncConflictRecord[];
    server_time: string;
  }>;
  pull: (params: { device_id: string; cursor: number; limit: number }) => Promise<{
    next_cursor: number;
    has_more: boolean;
    operations: Record<string, unknown>[];
    open_conflicts_count: number;
    server_time: string;
  }>;
};

export type StorageAdapter = {
  getItem: (key: string) => Promise<string | null>;
  setItem: (key: string, value: string) => Promise<void>;
  removeItem: (key: string) => Promise<void>;
};
