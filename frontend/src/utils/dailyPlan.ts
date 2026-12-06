/**
 * Today's plan (GET /api/plan/today): types and the small decisions screens share.
 * No React Native imports, so tests/daily-plan.test.mjs runs it in Node.
 * The server decides the plan, progress and streak; this file only presents them.
 */

export type ActivityKind = 'review' | 'weak' | 'new' | 'context' | 'recall';

export type PlanActivity = {
  id: string;
  kind: ActivityKind;
  title: string;
  description: string;
  mode: string | null;
  word_ids: string[];
  done: number;
  total: number;
  remaining_word_ids: string[];
  completed: boolean;
  deferred?: number;
  estimated_minutes: number;
  estimated_minutes_left: number;
};

export type PlanDay = { date: string; words: number; qualified: boolean };

export type DailyPlan = {
  date: string;
  is_new_student: boolean;
  target: number;
  estimated_minutes: number;
  review_backlog: number;
  activities: PlanActivity[];
  done_items: number;
  total_items: number;
  completed: boolean;
  /** Planned new-word items held back because today's new-word limit was used elsewhere. */
  deferred_items: number;
  /** New words still allowed today; null = unlimited. */
  new_words_left: number | null;
  timezone: string;
  next_activity: string | null;
  minutes_left: number;
  accuracy: number | null;
  reviews_due: number;
  streak: { current: number; longest: number; today_counted: boolean; min_words: number };
  week: { days: PlanDay[]; qualified_days: number; of: number };
  mastery: { learned: number; mastered: number };
  next_milestone: { key: string; title: string; desc: string; goal: number; value: number; progress: number } | null;
};

/** The app's Date.getTimezoneOffset() (minutes, UTC minus local) right now. */
export const tzOffset = (d: Date = new Date()) => d.getTimezoneOffset();

/**
 * The device's IANA time zone ("Asia/Kolkata"), or null if the JS engine cannot tell.
 * The server prefers it: it knows daylight-saving rules, so past and future local days
 * are exact. The offset is always sent as well, as a fallback.
 */
export function clientTimeZone(): string | null {
  try {
    const z = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof z === 'string' && /^[A-Za-z][A-Za-z0-9_+\-]*(\/[A-Za-z0-9_+\-]+){0,2}$/.test(z) && z.length <= 64 ? z : null;
  } catch {
    return null;
  }
}

export type Clock = { tz: string | null; tz_offset: number };

/** The student's clock, sent with every request that depends on the local day. */
export function clientClock(d: Date = new Date()): Clock {
  return { tz: clientTimeZone(), tz_offset: tzOffset(d) };
}

/** Query string for the clock: "tz=Asia%2FKolkata&tz_offset=-330" (tz omitted if unknown). */
export function clockQuery(c: Clock = clientClock()): string {
  const p = new URLSearchParams();
  if (c.tz) p.set('tz', c.tz);
  p.set('tz_offset', String(c.tz_offset));
  return p.toString();
}

/** Request-body fields for the clock (omits tz if unknown). */
export function clockBody(c: Clock = clientClock()): { tz?: string; tz_offset: number } {
  return c.tz ? { tz: c.tz, tz_offset: c.tz_offset } : { tz_offset: c.tz_offset };
}

/** Cache key: changes when the device's zone or offset changes (travel, DST). */
export const planQueryKey = (c: Clock = clientClock()) => ['plan-today', c.tz ?? '', c.tz_offset] as const;

export function planPath(c: Clock = clientClock()): string {
  return `/plan/today?${clockQuery(c)}`;
}

export function activitySessionHref(activityId: string): string {
  return `/session?source=plan&ref=${encodeURIComponent(activityId)}`;
}

export function findActivity(plan: DailyPlan | null | undefined, id: string | null | undefined): PlanActivity | null {
  if (!plan || !id) return null;
  return plan.activities.find((a) => a.id === id) ?? null;
}

export function nextActivity(plan: DailyPlan | null | undefined): PlanActivity | null {
  return findActivity(plan, plan?.next_activity ?? null);
}

export type PlanAction = { label: string; href: string | null; kind: 'start' | 'continue' | 'done' | 'empty' };

/** The single main action for today: start, continue, or nothing left. */
export function primaryPlanAction(plan: DailyPlan | null | undefined): PlanAction {
  if (!plan || plan.total_items === 0) return { label: 'Explore new words', href: null, kind: 'empty' };
  if (plan.completed) return { label: "Today's plan is done", href: null, kind: 'done' };
  const next = nextActivity(plan);
  const href = next ? activitySessionHref(next.id) : null;
  if (plan.done_items === 0) {
    return { label: plan.is_new_student ? 'Start your first session' : "Start today's plan", href, kind: 'start' };
  }
  return { label: 'Continue learning', href, kind: 'continue' };
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "Next: Learn new words · 5 left · about 4 min" */
export function nextLine(plan: DailyPlan | null | undefined): string | null {
  const next = nextActivity(plan);
  if (!plan || !next) return null;
  const left = next.total - next.done;
  return `Next: ${next.title} · ${left} left · about ${Math.max(1, next.estimated_minutes_left)} min`;
}

export function streakLine(plan: DailyPlan | null | undefined): string | null {
  if (!plan) return null;
  const { current, today_counted, min_words } = plan.streak;
  if (current <= 0) return `Practise ${min_words} words today to start a streak.`;
  if (today_counted) return `${plural(current, 'day')} in a row. Today counts.`;
  return `${plural(current, 'day')} in a row. Practise ${min_words} words today to keep it.`;
}

export function deferredLine(plan: DailyPlan | null | undefined): string | null {
  if (!plan || !plan.deferred_items) return null;
  return `${plural(plan.deferred_items, 'new word')} moved to tomorrow: today's new-word limit is used.`;
}

export function backlogLine(plan: DailyPlan | null | undefined): string | null {
  if (!plan || plan.review_backlog <= 0) return null;
  return `${plural(plan.review_backlog, 'more review')} will come in the next days, so today stays manageable.`;
}

/** Completion state after a plan session finishes. */
export function afterSession(plan: DailyPlan | null | undefined): { title: string; action: PlanAction | null } {
  if (!plan) return { title: '', action: null };
  if (plan.completed) return { title: "Today's plan is complete", action: null };
  const next = nextActivity(plan);
  return {
    title: `${plan.done_items} of ${plan.total_items} done today`,
    action: next ? { label: `Continue: ${next.title}`, href: activitySessionHref(next.id), kind: 'continue' } : null,
  };
}
