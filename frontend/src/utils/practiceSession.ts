/** Shared types and labels for practice sessions (no scoring here: the server scores). */
import type { ServerSession } from '@/src/utils/serverSession';

export type QuestionCard = {
  headword: string; phonetic?: string | null; simple_definition?: string | null; easy_meaning?: string | null;
  example?: string | null; cefr?: string | null; part_of_speech?: string | null; synonyms?: string[];
};

export type Question = {
  question_id: string;
  attempt_key: string;
  word_id: string;
  headword: string;
  mode: string;
  prompt: string;
  options: string[];
  /** Only before the server stores sessions, or for an item already answered. */
  answer?: string;
  explanation?: string | null;
  example?: string | null;
  /** Why this kind of question was chosen (from the adaptive engine; never contains the answer). */
  why?: string | null;
  input?: 'text' | 'sentence';
  hint?: string | null;
  audio?: boolean;
  /** listening_sentence: the prompt is one stored example sentence, not the word alone */
  audio_kind?: 'word' | 'sentence';
  sentence?: string | null;
  example_index?: number | null;
  teach?: boolean;
  reinforce?: boolean;
  status?: string;
  metadata?: { option_notes?: Record<string, string>; sentence?: string; scored?: boolean };
  card: QuestionCard;
  /** Set on an item already answered in a stored session. */
  result?: { correct: boolean };
};

export type StartResponse = {
  questions: Question[];
  count: number;
  scored_count?: number;
  source: string;
  session_id: string;
  /** Unseen words were left out: today's new-word limit is used. */
  new_limit_reached?: boolean;
  /** Stored sessions (server with migration 015): revision and where to continue. */
  revision?: number;
  session_status?: 'active' | 'completed' | 'abandoned';
  next_position?: number | null;
  /** A retried start: the session created by the first request. */
  already_started?: boolean;
};

export type AnswerResult = {
  correct: boolean;
  correct_answer?: string | null;
  status?: string;
  mastery_score?: number;
  just_mastered?: boolean;
  duplicate?: boolean;
  /** The stored session after this answer (the server decides what comes next). */
  session?: ServerSession;
};

export type SessionResult = { word_id: string; headword: string; mode: string; correct: boolean; status?: string };

export type SummaryWord = {
  word_id: string; headword: string; simple_definition?: string | null; correct: number; wrong: number;
  improved: boolean; needs_review: boolean; status_after?: string | null;
};

export type ServerSummary = {
  answered: number; correct: number; accuracy: number | null; words_practised: number;
  words: SummaryWord[]; needs_review: string[]; improved: string[]; newly_mastered: string[];
};

export const isScored = (q: Question) => q.mode !== 'sentence_usage';

/**
 * Scored questions that were passed without a recorded answer (the server refused the answer,
 * e.g. today's new-word limit; audio could not play; a withdrawn question). They are not in the
 * summary's numbers, so the summary says so: "2 of 2 correct" must not read as if a skipped
 * answer had been accepted.
 */
export function notCountedLine(n: number): string | null {
  if (!Number.isFinite(n) || n <= 0) return null;
  return n === 1
    ? '1 question was skipped and is not counted in these results.'
    : `${n} questions were skipped and are not counted in these results.`;
}

export const MODE_LABEL: Record<string, string> = {
  multiple_choice: 'Meaning',
  word_recognition: 'Find the word',
  fill_blank: 'Complete the sentence',
  sentence_completion: 'Complete the sentence',
  synonym_select: 'Similar meaning',
  antonym_select: 'Opposite meaning',
  spelling: 'Spelling',
  context_choice: 'Meaning in context',
  listening_choice: 'Listening',
  listening_spelling: 'Listen and spell',
  listening_sentence: 'Listen to a sentence',
  collocation: 'Natural word partners',
  sentence_usage: 'Use it',
  true_false: 'True or false',
  confusing_words: 'Easily confused',
  word_family: 'Word family',
  word_usage: 'Usage',
  definition_recall: 'Meaning',
};

type SourceMeta = { title: string; objective: string; emptyTitle: string; emptyText: string };

const SOURCES: Record<string, SourceMeta> = {
  mission: {
    title: "Today's session", objective: 'Your reviews and new words for today, in one session.',
    emptyTitle: "Nothing left for today", emptyText: "You've finished today's plan. You can still practise saved words or a topic.",
  },
  new: {
    title: 'Learn new words', objective: 'Meet each word, then check that it makes sense to you.',
    emptyTitle: 'No new words right now', emptyText: "You've reached today's new-word limit or learned everything available at the moment.",
  },
  review: {
    title: 'Review due words', objective: 'Recall words that are due, starting with the ones you are most likely to forget.',
    emptyTitle: 'No reviews due', emptyText: 'Words come back here when it is time to review them.',
  },
  smart: {
    title: 'Smart Review', objective: 'Words you are most likely to forget come first. Mastered words come back now and then to stay fresh.',
    emptyTitle: 'No reviews due', emptyText: 'Words come back here when it is time to review them.',
  },
  listening: {
    title: 'Listening practice', objective: 'Listen to each word, then choose it or spell it.',
    emptyTitle: 'Nothing to listen to yet', emptyText: 'Practise some words first, or turn on sound. Listening uses words you have already met.',
  },
  slipping: {
    title: 'Words slipping away', objective: 'Strengthen words you are starting to forget.',
    emptyTitle: 'Nothing is slipping', emptyText: 'Your recent words are holding well.',
  },
  weak: {
    title: 'Strengthen weak words', objective: 'Focus on the words you have missed most.',
    emptyTitle: 'No weak words', emptyText: "Words you find hard will appear here after you've practised them.",
  },
  saved: {
    title: 'Saved words', objective: 'Practise the words you saved.',
    emptyTitle: 'No saved words', emptyText: 'Save words from their page to practise them here.',
  },
  topic: { title: 'Topic practice', objective: 'Practise words from one topic.', emptyTitle: 'No words here yet', emptyText: 'Try another topic.' },
  level: { title: 'Level practice', objective: 'Practise words at one level.', emptyTitle: 'No words at this level', emptyText: 'Try another level.' },
  exam: { title: 'Exam practice', objective: 'Practise words from your exam list.', emptyTitle: 'No words here yet', emptyText: 'Try another exam.' },
  word: { title: 'Practise this word', objective: 'A short check on one word.', emptyTitle: 'Nothing to practise', emptyText: 'This word could not be loaded.' },
  list: { title: 'Practice set', objective: 'Practise a small set of related words.', emptyTitle: 'Nothing to practise', emptyText: 'These words could not be loaded.' },
  path: {
    title: 'Learning path', objective: 'The current stage of your path: unfinished words first.',
    emptyTitle: 'This stage is done', emptyText: 'Open your path to see the next stage.',
  },
};

const PLAN_STEPS: Record<string, SourceMeta> = {
  review: { title: 'Review due words', objective: "Today's plan: recall the words that are due.",
    emptyTitle: 'Reviews done for today', emptyText: 'This part of your plan is finished.' },
  weak: { title: 'Strengthen weak words', objective: "Today's plan: words you missed recently.",
    emptyTitle: 'Weak words done', emptyText: 'This part of your plan is finished.' },
  new: { title: 'Learn new words', objective: "Today's plan: meet each word, then check it makes sense.",
    emptyTitle: 'New words done for today', emptyText: 'This part of your plan is finished.' },
  context: { title: 'Use words in context', objective: "Today's plan: choose the word that fits the sentence.",
    emptyTitle: 'Context practice done', emptyText: 'This part of your plan is finished.' },
  recall: { title: 'Quick recall check', objective: "Today's plan: recall recent words from memory.",
    emptyTitle: 'Recall check done', emptyText: 'This part of your plan is finished.' },
};

export function sourceMeta(source: string, ref?: string): SourceMeta {
  if (source === 'plan') {
    return PLAN_STEPS[ref ?? ''] ?? { title: "Today's plan", objective: 'Your personal plan for today.',
      emptyTitle: 'Nothing left here', emptyText: 'This part of your plan is finished.' };
  }
  const m = SOURCES[source] ?? SOURCES.list;
  if (source === 'level' && ref) return { ...m, title: `${ref.toUpperCase()} practice` };
  return m;
}
