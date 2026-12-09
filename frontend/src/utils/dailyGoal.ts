/**
 * Today's goal and the day's learning numbers, shared by Home, Practice and Profile.
 * No React Native imports, so tests/home.test.mjs runs it in Node.
 *
 * Definitions (all from GET /api/home/summary, counted on the student's local day):
 *  - words practised today (the daily goal): distinct words started or reviewed today.
 *    One word counts once however many questions it had.
 *  - words learned today: words started today (`today.new_words`).
 *  - reviews completed: distinct words reviewed today that were not started today
 *    (`today.reviews`), so a new word is never also counted as a review.
 *  - questions answered: every answer submitted today (`today.answered`).
 *  - learning time: not measured; only an estimate of what is left is shown.
 *  - XP: the app has no XP.
 *
 * Why the goal counts words practised rather than only new words: the daily target is sized
 * from the time budget for reviews plus new words (due reviews come first), and the Free plan
 * allows 8 new words a day while targets reach 24. A new-words-only goal could be unreachable
 * and would penalise doing due reviews.
 */
import type { Clock, DailyPlan } from '@/src/utils/dailyPlan';

export type GoalSummary = {
  date: string;
  goal: { target: number; done: number; daily_minutes: number };
  today: { words_practiced: number; new_words: number; reviews: number; answered: number; correct: number };
};

/** Words a day for a time budget: the server's rule (home_summary.daily_target). */
export const dailyTarget = (minutes: number | null | undefined) => Math.max(5, Math.round((minutes || 10) * 1.2));

/** The device's local calendar day, "YYYY-MM-DD". */
export function localDay(d: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/**
 * Cache key for /home/summary. Every screen that shows today's numbers uses it, so they
 * read one cached response. It changes with the zone, the offset and the local day, so a
 * new day (or travel) fetches fresh numbers instead of showing yesterday's.
 */
export const homeSummaryKey = (c: Clock, day: string = localDay()) =>
  ['home-summary', c.tz ?? '', c.tz_offset, day] as const;

/** True when the response is for an earlier day than the device's (e.g. cached past midnight). */
export function isStale(s: Pick<GoalSummary, 'date'> | null | undefined, day: string = localDay()): boolean {
  return !!s && typeof s.date === 'string' && s.date < day;
}

export type GoalProgress = {
  done: number;
  target: number;
  remaining: number;
  complete: boolean;
  fraction: number;
  /** Estimated minutes to reach the target; 0 when complete. */
  minutesLeft: number;
};

export function goalProgress(s: Pick<GoalSummary, 'goal'>): GoalProgress {
  const target = Math.max(0, Math.round(s.goal.target || 0));
  const done = Math.min(target, Math.max(0, Math.round(s.goal.done || 0)));
  const remaining = Math.max(0, target - done);
  const minutes = s.goal.daily_minutes || 10;
  const minutesLeft = remaining && target ? Math.max(1, Math.ceil((remaining * minutes) / target)) : 0;
  return { done, target, remaining, complete: target > 0 && remaining === 0, fraction: target ? done / target : 0, minutesLeft };
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "4 of 12 words practised today": the same words on Home, Practice and Profile.
 * Never "words learned": the goal includes reviews. */
export const goalLabel = (g: Pick<GoalProgress, 'done' | 'target'>) => `${g.done} of ${g.target} words practised today`;

/** What counts toward the daily goal, shown under it. */
export const GOAL_EXPLANATION =
  'Every word you learn or review counts once a day, however many questions it has. Days follow your time zone.';

export const METRIC_LABELS = {
  wordsPractised: 'Words practised today',
  wordsLearned: 'New words learned today',
  reviewsCompleted: 'Reviews completed today',
} as const;

/** The three day metrics, labelled the same on every screen. */
export function dayMetricRows(s: Pick<GoalSummary, 'today'>): { key: keyof typeof METRIC_LABELS; value: number; label: string }[] {
  const m = dayMetrics(s);
  return (['wordsPractised', 'wordsLearned', 'reviewsCompleted'] as const).map((key) => ({ key, value: m[key], label: METRIC_LABELS[key] }));
}

export const goalA11yLabel = (g: Pick<GoalProgress, 'done' | 'target'>) =>
  `Daily goal: ${g.done} of ${g.target} words practised today`;

/** "8 words to go · about 7 min left", or what was done once the goal is reached. */
export function goalNote(g: GoalProgress, s: Pick<GoalSummary, 'today'>): string {
  if (g.complete) return `You practised ${plural(s.today.words_practiced, 'word')} today.`;
  return `${plural(g.remaining, 'word')} to go · about ${g.minutesLeft} min left`;
}

export type DayMetrics = { wordsPractised: number; wordsLearned: number; reviewsCompleted: number; questionsAnswered: number };

export function dayMetrics(s: Pick<GoalSummary, 'today'>): DayMetrics {
  const wordsLearned = Math.max(0, s.today.new_words || 0);
  const reviewsCompleted = Math.max(0, s.today.reviews || 0);
  return {
    // new + reviewed are disjoint, so they add up to the distinct words practised
    wordsPractised: Math.max(s.today.words_practiced || 0, wordsLearned + reviewsCompleted),
    wordsLearned,
    reviewsCompleted,
    questionsAnswered: Math.max(0, s.today.answered || 0),
  };
}

export type Continuation =
  | { kind: 'session'; href: string }
  | { kind: 'path'; href: string }
  | { kind: 'word'; href: string }
  | null;

/**
 * The one thing to continue, most relevant first: an unfinished session (it holds the
 * student's answers), then the next step of the active learning path, then the last word.
 */
export function pickContinuation(o: {
  sessionHref: string | null;
  pathHref: string | null;
  wordHref: string | null;
}): Continuation {
  if (o.sessionHref) return { kind: 'session', href: o.sessionHref };
  if (o.pathHref) return { kind: 'path', href: o.pathHref };
  if (o.wordHref) return { kind: 'word', href: o.wordHref };
  return null;
}

/** The goal card's subtitle when the plan has nothing left (or failed to load). */
export function planNote(plan: DailyPlan | null | undefined): string | null {
  if (!plan) return null;
  if (plan.completed) return 'Come back tomorrow for your next plan.';
  if (!plan.total_items) return 'Nothing planned today.';
  return null;
}
