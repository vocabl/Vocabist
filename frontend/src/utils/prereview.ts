// Pure helpers for the admin NVIDIA pre-review screen. No React or network imports (tested with node --test).

export type PrereviewOutcome = 'ready_for_human_review' | 'needs_correction' | 'uncertain' | 'blocked';
export type PrereviewKind = 'word' | 'article' | 'scenario' | 'comparison';

export type PrereviewCheck = { code: string; label: string; status: 'pass' | 'fail' | 'uncertain' | 'not_applicable'; note?: string; source?: string };
export type PrereviewSuggestion = { field: string; original: string | null; suggested: string; reason?: string; acceptable: boolean };
export type PrereviewResult = {
  item_id: string; kind: PrereviewKind; outcome: PrereviewOutcome; checks: PrereviewCheck[];
  issues: { field: string; problem: string; severity: 'high' | 'medium' | 'low' }[];
  suggestions: PrereviewSuggestion[]; confidence: number | null; uncertainties: string[];
  human_verification_important: boolean; gate_blocking: string[]; model: string; reviewed_at: string;
};
export type PrereviewSummary = {
  subject: string; outcome: PrereviewOutcome; model?: string; created_at?: string; content_hash?: string;
  issues: number; suggestions: number; uncertainties: number; human_verification_important: boolean;
};

export const KINDS: PrereviewKind[] = ['word', 'article', 'scenario', 'comparison'];

export const OUTCOME_TEXT: Record<PrereviewOutcome, string> = {
  ready_for_human_review: 'No problems found: ready for your review',
  needs_correction: 'Needs correction',
  uncertain: 'Uncertain: check the facts',
  blocked: 'Blocked by a quality check',
};

export function outcomeText(o: string): string {
  return OUTCOME_TEXT[o as PrereviewOutcome] ?? o.replace(/_/g, ' ');
}

export function outcomeTone(o: string): 'brand' | 'warn' | 'neutral' {
  return o === 'ready_for_human_review' ? 'brand' : o === 'needs_correction' || o === 'blocked' ? 'warn' : 'neutral';
}

/** Checks a person should look at first: failures, then uncertain ones. Passes are hidden. */
export function attentionChecks(checks: PrereviewCheck[] | null | undefined): PrereviewCheck[] {
  const rank = { fail: 0, uncertain: 1 } as Record<string, number>;
  return (checks ?? []).filter((c) => c.status in rank).sort((a, b) => rank[a.status] - rank[b.status]);
}

/** "word:put-off" -> { kind: 'word', id: 'put-off' } */
export function splitSubject(subject: string): { kind: string; id: string } {
  const i = subject.indexOf(':');
  return i < 0 ? { kind: '', id: subject } : { kind: subject.slice(0, i), id: subject.slice(i + 1) };
}

/** Counts line for the screen header, in a fixed order. */
export function countsLine(counts: Partial<Record<PrereviewOutcome, number>> | null | undefined): string {
  const order: PrereviewOutcome[] = ['needs_correction', 'uncertain', 'blocked', 'ready_for_human_review'];
  const parts = order.filter((o) => counts?.[o]).map((o) => `${counts![o]} ${outcomeText(o).split(':')[0].toLowerCase()}`);
  return parts.length ? parts.join(' · ') : 'No pre-reviews yet';
}

export function runSummary(r: { reviewed: unknown[]; failed: { reason: string }[]; remaining: number; stopped?: string | null }): string {
  const parts = [`${r.reviewed.length} pre-reviewed`];
  if (r.failed.length) parts.push(`${r.failed.length} failed (${[...new Set(r.failed.map((f) => f.reason))].join(', ')})`);
  parts.push(`${r.remaining} left`);
  if (r.stopped === 'provider_failures') parts.push('stopped: the provider is failing, try later');
  if (r.stopped === 'time_budget') parts.push('stopped for now: run again to continue');
  return `${parts.join(', ')}. Nothing was approved or published.`;
}
