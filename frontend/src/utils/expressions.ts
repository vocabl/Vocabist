// Pure helpers for phrasal verbs, idioms, expressions and comparisons (no React imports).

export type ExpressionItem = {
  id: string; headword: string; entry_type: 'phrasal_verb' | 'idiom' | 'expression'; cefr?: string | null;
  register?: string | null; simple_definition?: string | null; grammar?: string | null; state: string; state_label: string;
  collection?: string | null;
};

export type CollectionFacet = { slug: string; name: string; count: number };

/** "/expressions?type=idiom&collection=idioms_expressions" (empty filters left out). */
export function expressionsPath(type: string, collection: string): string {
  const sp = new URLSearchParams();
  if (type) sp.set('type', type);
  if (collection) sp.set('collection', collection);
  const qs = sp.toString();
  return qs ? `/expressions?${qs}` : '/expressions';
}

/** Collection chips only for collections that have published entries (older servers send none). */
export function collectionChips(list: CollectionFacet[] | undefined): CollectionFacet[] {
  return (list ?? []).filter((c) => c && c.slug && c.count > 0);
}

export const EXPRESSION_FILTERS = [
  { type: '', label: 'All' }, { type: 'phrasal_verb', label: 'Phrasal verbs' },
  { type: 'idiom', label: 'Idioms' }, { type: 'expression', label: 'Expressions' },
] as const;

/** Practice set: expressions the learner has started but not mastered, else the first new ones. */
export function practiseHref(items: ExpressionItem[], max = 8): string | null {
  const learning = items.filter((i) => ['learning', 'struggling', 'approaching_mastery'].includes(i.state));
  const fresh = items.filter((i) => ['new', 'discovered', 'saved'].includes(i.state));
  const ids = [...learning, ...fresh].slice(0, max).map((i) => i.id);
  return ids.length ? `/session?source=list&ref=${ids.join(',')}` : null;
}

export type ComparisonSummary = { id: string; title: string; level: string; headwords: string[]; summary: string; done?: boolean; category?: string };

/** "borrow · lend" */
export function comparisonPair(c: Pick<ComparisonSummary, 'headwords'>): string {
  return c.headwords.join(' · ');
}

export type WordExtras = {
  entry_type?: string | null; literal_meaning?: string | null;
  regional_notes?: { variant: string; note: string }[] | null; dialogue?: { speaker: string; text: string }[] | null;
};

/** Whether the word page needs a "How it's used" block for an expression. */
export function hasUsageBlock(w: WordExtras, grammar?: string | null): boolean {
  return Boolean(grammar || w.literal_meaning || (w.dialogue && w.dialogue.length) || (w.regional_notes && w.regional_notes.length));
}

export const ENTRY_LABEL: Record<string, string> = {
  phrasal_verb: 'Phrasal verb', idiom: 'Idiom', expression: 'Expression',
};
