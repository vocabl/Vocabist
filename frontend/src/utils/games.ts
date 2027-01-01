/** Shared types and pure helper utilities for Vocabist Games. */

export type GameId =
  | 'match_cards'
  | 'memory_cards'
  | 'speed_blitz'
  | 'word_builder'
  | 'crossword'
  | 'gravity_challenge'
  | 'rapid_fire'
  | 'guess_the_image'
  | 'daily_treasure_hunt';

export type Difficulty = 'easy' | 'medium' | 'hard';

export type GameMeta = {
  id: GameId;
  name: string;
  tagline: string;
  description: string;
  category: string;
  icon: string;
  accent_token: 'brand' | 'accent';
  difficulty_levels: Difficulty[];
  question_types: string[];
  availability: string;
  estimated_minutes: number;
  config: Record<string, any>;
  scoring: Record<string, any>;
};

export type GameSessionSummary = {
  id?: string;
  session_id?: string;
  game_id: GameId;
  game_name?: string;
  difficulty: Difficulty;
  status: 'active' | 'paused' | 'completed' | 'abandoned';
  score: number;
  total_items: number;
  resolved_items?: number;
  attempted_count: number;
  correct_count: number;
  incorrect_count: number;
  accuracy: number;
  best_streak: number;
  hints_used: number;
  avg_response_ms: number;
  duration_ms: number;
  missed_word_ids?: string[];
  xp_awarded?: number;
  xp_status?: string;
  fsrs_mastery_modified?: boolean;
  fsrs_note?: string;
  started_at?: string;
  completed_at?: string | null;
};

export type GameStats = {
  total_sessions: number;
  completed_sessions: number;
  /** Genuinely in-progress (active/paused) and abandoned sessions, never counted as completed. */
  active_sessions?: number;
  abandoned_sessions?: number;
  total_correct: number;
  avg_accuracy: number;
  /** Question-weighted accuracy across completed sessions (correct / answered). */
  question_accuracy?: number;
  answered_questions?: number;
  current_streak_days?: number;
  best_score: number;
  favourite_game_id: GameId | null;
  per_game: {
    game_id: GameId;
    name: string;
    played: number;
    completed: number;
    best_score: number;
    avg_accuracy: number;
  }[];
  accuracy_trend: {
    session_id: string;
    game_id: GameId;
    accuracy: number;
    score: number;
    completed_at: string | null;
  }[];
  areas_needing_improvement: {
    game_id: GameId;
    name: string;
    avg_accuracy: number;
  }[];
  recommended_difficulty: Difficulty;
  xp_status: string;
  fsrs_mastery_modified: boolean;
};

export type FutureGameItem = {
  id: string;
  name: string;
  status: string;
  category: string;
  note?: string;
};

export type GamesHubData = {
  featured_game: GameMeta;
  daily_challenge: {
    date: string;
    game_id: GameId;
    game_name: string;
    difficulty: Difficulty;
    target: string;
    completed: boolean;
  };
  categories: string[];
  games: GameMeta[];
  recent_sessions: GameSessionSummary[];
  stats: GameStats;
  future_backlog: FutureGameItem[];
};

export type AttemptResult = {
  correct: boolean;
  score_delta: number;
  expected: string | null;
  item_resolved: boolean;
  score: number;
  correct_count: number;
  incorrect_count: number;
  current_streak: number;
  accuracy: number;
  completed_item_ids: string[];
  fsrs_mastery_modified: boolean;
};

export type ActiveSession = GameSessionSummary & {
  id: string;
  relaxed: boolean;
  payload: Record<string, any>;
};

export function formatDuration(ms: number): string {
  const s = Math.max(0, Math.round((ms || 0) / 1000));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return m > 0 ? `${m}m ${String(rem).padStart(2, '0')}s` : `${rem}s`;
}

export function difficultyLabel(d: Difficulty): string {
  if (d === 'easy') return 'Foundation';
  if (d === 'hard') return 'Mastery';
  return 'Core';
}

export function filterGamesByCategory(games: GameMeta[], category: string): GameMeta[] {
  if (!category || category === 'All') return games;
  return games.filter((g) => g.category === category);
}

/** Anti-exploit guard for Memory Cards: never allow more than `maxOpen` face-up cards. */
export function canRevealMemoryCard(
  openCardIds: string[],
  matchedPairIds: Set<string>,
  cardId: string,
  pairId: string,
  locked: boolean,
  maxOpen = 2,
): boolean {
  if (locked) return false;
  if (matchedPairIds.has(pairId)) return false;
  if (openCardIds.includes(cardId)) return false;
  if (openCardIds.length >= maxOpen) return false;
  return true;
}

export const GAME_LABELS: Record<GameId, string> = {
  match_cards: 'Match Cards',
  memory_cards: 'Memory Cards',
  speed_blitz: 'Speed Blitz',
  word_builder: 'Word Builder',
  crossword: 'Crossword',
  gravity_challenge: 'Gravity Challenge',
  rapid_fire: 'Rapid Fire',
  guess_the_image: 'Guess the Image',
  daily_treasure_hunt: 'Daily Treasure Hunt',
};
