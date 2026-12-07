// Pure helpers for learning paths, recommendations and scenarios (no React or network imports).

export type PathStatus = 'active' | 'paused' | 'completed' | 'abandoned';
export type StageKind = 'learn' | 'partners' | 'scenario' | 'read' | 'use' | 'review' | 'custom' | 'expressions';
export type StageState = 'done' | 'current' | 'todo' | 'unavailable';

export type PathStage = {
  key: string; kind: StageKind; title: string; why: string; state: StageState;
  word_ids: string[]; done_items: number; total_items: number; href: string | null;
  ref_title?: string | null; minutes?: number | null;
};
export type PathWord = { id: string; headword: string; cefr?: string | null; state: string; state_label: string };
export type LearningPath = {
  id: string; goal: string; goal_name: string; title: string; description: string; level: string | null;
  status: PathStatus; personalization: string[]; stages: PathStage[]; words: PathWord[];
  progress: { done: number; total: number; percent: number };
  stages_done: number; stages_total: number; current_stage: string | null;
  next_activity: { stage: string; title: string; href: string | null; kind: StageKind } | null;
  review_due: number; estimated_minutes_left: number; estimated_days_left: number; generator: string;
};
export type PathSummary = Pick<LearningPath, 'id' | 'goal' | 'goal_name' | 'title' | 'level' | 'status' | 'progress'
  | 'stages_done' | 'stages_total' | 'next_activity' | 'estimated_minutes_left'>;

export const STAGE_ICON: Record<StageKind, string> = {
  learn: 'book-open-variant', partners: 'puzzle-outline', scenario: 'forum-outline', read: 'newspaper-variant-outline',
  use: 'pencil-outline', review: 'refresh', custom: 'bookmark-plus-outline', expressions: 'format-quote-open',
};

export function stageStateLabel(s: StageState): string {
  return { done: 'Done', current: 'Now', todo: 'Later', unavailable: 'Not available' }[s];
}

/** "2 of 6 stages · 40%" */
export function pathProgressLabel(p: Pick<LearningPath, 'stages_done' | 'stages_total' | 'progress'>): string {
  return `${p.stages_done} of ${p.stages_total} ${p.stages_total === 1 ? 'stage' : 'stages'} · ${p.progress.percent}%`;
}

/** "About 25 minutes (3 days at your pace)", or null when nothing is left. */
export function timeLeftLabel(p: Pick<LearningPath, 'estimated_minutes_left' | 'estimated_days_left'>): string | null {
  if (!p.estimated_minutes_left) return null;
  const days = p.estimated_days_left;
  return `About ${p.estimated_minutes_left} minutes left${days > 1 ? ` (${days} days at your daily pace)` : ''}`;
}

export type PathAction = { status: 'active' | 'paused' | 'abandoned'; label: string; destructive?: boolean };

/** Status changes the server allows from each state (completed and abandoned are final). */
export function pathActions(s: PathStatus): PathAction[] {
  if (s === 'active') return [{ status: 'paused', label: 'Pause path' }, { status: 'abandoned', label: 'Stop this path', destructive: true }];
  if (s === 'paused') return [{ status: 'active', label: 'Resume path' }, { status: 'abandoned', label: 'Stop this path', destructive: true }];
  return [];
}

export type GoalOption = { goal: string; name: string; yours: boolean };

/** The learner's own goals first, then the rest; each goal once. */
export function goalOptions(goals: { goal: string; name: string }[], yours: string[] = []): GoalOption[] {
  const mine = new Set(yours);
  return [...goals].map((g) => ({ ...g, yours: mine.has(g.goal) }))
    .sort((a, b) => Number(b.yours) - Number(a.yours));
}

// ---------------------------------------------------------------- recommendations
export type Recommendation = {
  kind: 'review' | 'struggling' | 'confusion' | 'recall_gap' | 'context_gap' | 'use_it' | 'listening_gap' | 'path' | 'grammar_gap';
  title: string; reason: string; href: string | null; word_ids: string[];
  words: { id: string; headword: string }[]; estimated_minutes: number | null;
};

export const RECOMMENDATION_ICON: Record<Recommendation['kind'], string> = {
  review: 'refresh', struggling: 'alert-circle-outline', confusion: 'call-split', recall_gap: 'brain',
  context_gap: 'text-box-outline', use_it: 'pencil-outline', listening_gap: 'headphones', path: 'map-marker-path',
  grammar_gap: 'swap-horizontal',
};

export function recommendationTone(kind: Recommendation['kind']): 'warning' | 'brand' {
  return kind === 'struggling' || kind === 'confusion' ? 'warning' : 'brand';
}

// ---------------------------------------------------------------- scenarios
export type ScenarioSummary = {
  id: string; title: string; category: string; category_label: string; level: string; objective: string;
  questions: number; done: boolean; for_your_goals: boolean;
};

/** Scenarios for the learner's goals first (the server already orders by level and history). */
export function groupScenarios(items: ScenarioSummary[]): { title: string; items: ScenarioSummary[] }[] {
  const yours = items.filter((s) => s.for_your_goals);
  const rest = items.filter((s) => !s.for_your_goals);
  return [
    ...(yours.length ? [{ title: 'For your goals', items: yours }] : []),
    ...(rest.length ? [{ title: yours.length ? 'More situations' : 'Situations', items: rest }] : []),
  ];
}

export const VARIANT_LABEL: Record<string, string> = {
  american: 'American English', british: 'British English', canadian: 'Canadian English',
  australian: 'Australian English', international: 'International English',
};

// ---------------------------------------------------------------- Home
export type HomeNext = {
  recommendation: Recommendation | null;
  path: Pick<LearningPath, 'id' | 'title' | 'goal_name' | 'progress' | 'stages_done' | 'stages_total' | 'next_activity' | 'review_due'> | null;
  reading: { id: string; title: string; level: string; minutes: number; reasons: string[] } | null;
};

/** Home already has a reviews card, so a review recommendation is not repeated there. */
export function homeRecommendation(h: HomeNext | null | undefined): Recommendation | null {
  const r = h?.recommendation;
  return r && r.kind !== 'review' && r.kind !== 'path' ? r : null;
}
