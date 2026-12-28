export type PersonalVocabTag = {
  id: string;
  name: string;
  color: string;
  icon: string;
  word_count?: number;
};

export type PersonalCollectionRef = {
  id: string;
  name: string;
  kind?: 'collection' | 'list';
};

export type CanonicalWordSnapshot = {
  id: string;
  headword: string;
  simple_definition?: string | null;
  ipa?: string | null;
  pronunciation?: string | null;
  part_of_speech?: string | null;
  cefr?: string | null;
  synonyms: string[];
  antonyms: string[];
  collocations: string[];
  example_sentences: string[];
  exam_tags: string[];
  provenance?: string;
};

export type PersonalVocabEntry = {
  id: string;
  word_id: string | null;
  headword: string;
  normalized_key: string;
  source: string;
  is_canonical: boolean;
  canonical: CanonicalWordSnapshot | null;
  personal_meaning: string | null;
  personal_notes: string | null;
  personal_example: string | null;
  mnemonic: string | null;
  is_favourite: boolean;
  is_archived: boolean;
  last_accessed_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  learning_status: 'not_started' | 'due' | 'learning' | 'relearning' | 'recalling' | 'mastered';
  is_weak: boolean;
  times_seen: number;
  next_review_at: string | null;
  tags: PersonalVocabTag[];
  collections: PersonalCollectionRef[];
};

export type PersonalCollection = {
  id: string;
  name: string;
  description: string;
  kind: 'collection' | 'list';
  icon: string;
  color: string;
  is_archived: boolean;
  is_private: boolean;
  share_token: string | null;
  share_include_notes: boolean;
  word_count: number;
  mastered_count: number;
  due_count: number;
  weak_count: number;
  created_at: string;
  updated_at: string;
  recently_added?: PersonalVocabEntry[];
};

export type SmartFolder = {
  id: string;
  name: string;
  icon: string;
  description: string;
  count: number;
};

export type LibraryOverview = {
  counts: {
    saved_words: number;
    practised_words: number;
    reviewed_words: number;
    mastered_words: number;
    needs_revision: number;
    learning: number;
    not_yet_studied: number;
    difficult_words: number;
    collections: number;
    tags: number;
    added_last_7_days: number;
  };
  fsrs_authoritative: boolean;
  status_breakdown: Record<string, number>;
  level_distribution: Record<string, number>;
  weekly_growth: { week: string; count: number }[];
  collection_distribution: { id: string; name: string; count: number; mastered: number }[];
  confusion_pairs_count: number;
  recently_accessed: PersonalVocabEntry[];
  recently_updated_collections: PersonalCollection[];
  smart_folders: SmartFolder[];
  suggested_next_action: { kind: string; label: string; href: string };
  persistence_mode?: string;
};

export type GameEligibility = {
  game_id: string;
  min_required: number;
  eligible_count: number;
  excluded_count: number;
  ready: boolean;
};

export const LEARNING_STATUS_LABELS: Record<string, string> = {
  not_started: 'Not started',
  due: 'Due',
  learning: 'Learning',
  relearning: 'Relearning',
  recalling: 'Recalling',
  mastered: 'Mastered',
};

export const COLLECTION_GAME_NAMES: Record<string, string> = {
  match_cards: 'Match Cards',
  memory_cards: 'Memory Cards',
  speed_blitz: 'Speed Blitz',
  word_builder: 'Word Builder',
  crossword: 'Crossword',
  gravity_challenge: 'Gravity Challenge',
};

export function learningStatusLabel(status: string | undefined): string {
  return LEARNING_STATUS_LABELS[status || 'not_started'] || 'Not started';
}

export function normalizeWordKey(input: string): string {
  return String(input || '').normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
}
