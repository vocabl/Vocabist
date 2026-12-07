// Pure helpers for the word-connections screen (no React or network imports).

export type LearnerState =
  | 'new' | 'discovered' | 'saved' | 'learning' | 'struggling' | 'approaching_mastery' | 'mastered' | 'maintenance';

export type ConnectionItem = {
  id: string; headword: string; cefr?: string | null; part_of_speech?: string | null;
  simple_definition?: string | null; state: LearnerState; state_label: string; reason: string; near_synonym?: boolean;
};
export type ConnectionGroup = { type: string; label: string; source: 'editorial' | 'topic'; items: ConnectionItem[] };
export type Connections = {
  word: { id: string; headword: string; state: LearnerState; state_label: string; topic?: string | null };
  groups: ConnectionGroup[];
  collocations: string[];
  state_counts: Record<LearnerState, number>;
  suggested_next: ConnectionItem | null;
  unresolved: number;
  comparisons?: { id: string; title: string; headwords: string[] }[];
};

/** Colour role for a state chip: only three tones, so the screen stays calm. */
export function stateTone(s: LearnerState): 'success' | 'warning' | 'neutral' {
  if (s === 'mastered' || s === 'maintenance' || s === 'approaching_mastery') return 'success';
  if (s === 'struggling') return 'warning';
  return 'neutral';
}

/** Words the learner can still add (not practised yet). */
export function canAdd(s: LearnerState): boolean {
  return s === 'new' || s === 'discovered' || s === 'saved';
}

/** One plain sentence summarising the neighbourhood, or null when there is nothing to say. */
export function connectionSummary(c: Connections | null | undefined): string | null {
  if (!c) return null;
  const items = c.groups.flatMap((g) => g.items);
  if (!items.length) return null;
  const known = items.filter((i) => i.state === 'mastered' || i.state === 'maintenance' || i.state === 'approaching_mastery').length;
  const learning = items.filter((i) => i.state === 'learning' || i.state === 'struggling').length;
  const fresh = items.filter((i) => canAdd(i.state)).length;
  const parts: string[] = [];
  if (known) parts.push(`${known} you know well`);
  if (learning) parts.push(`${learning} you are learning`);
  if (fresh) parts.push(`${fresh} new to you`);
  return `${items.length} connected ${items.length === 1 ? 'word' : 'words'}: ${parts.join(', ')}.`;
}
