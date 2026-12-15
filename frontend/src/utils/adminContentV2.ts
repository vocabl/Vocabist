// Admin review of listening exercises, drills and word collections (Track B). Pure, no React
// (tests/content-v2.test.mjs).

export const V2_KINDS = [
  { kind: 'listening', label: 'Listening' },
  { kind: 'drills', label: 'Listen and Repeat' },
  { kind: 'words', label: 'Word collections' },
] as const;

export const V2_STATUSES = ['NOT_IMPORTED', 'REVIEW', 'PUBLISHED', 'ARCHIVED'] as const;

export const COLLECTION_NAMES: Record<string, string> = {
  real_world_english: 'Real-world English', idioms_expressions: 'Idioms and expressions', phrasal_verbs: 'Phrasal verbs',
};

export const STATUS_NAMES: Record<string, string> = {
  NOT_IMPORTED: 'Not imported', DRAFT: 'Draft', REVIEW: 'Awaiting review', PUBLISHED: 'Published', ARCHIVED: 'Archived',
};

/** Only stored rows awaiting review can be changed in bulk (the server skips the rest anyway). */
export function selectable(status: string): boolean {
  return status === 'REVIEW';
}

/**
 * Whether a bulk action may be sent: something selected, the typed count equals the selection,
 * a reason for reject (3+ characters), and "I reviewed every one" for publish.
 */
export function bulkReady(selected: number, typed: string, action: 'publish' | 'reject', reason: string, reviewed: boolean): boolean {
  if (selected < 1 || Number(typed.trim()) !== selected || !/^\d+$/.test(typed.trim())) return false;
  return action === 'reject' ? reason.trim().length >= 3 : reviewed;
}

/** One-line result of a bulk action. */
export function bulkSummary(r: { changed: string[]; skipped: unknown[]; blocked: unknown[]; conflict: string[]; not_found: string[] }): string {
  const parts = [`${r.changed.length} changed`];
  if (r.skipped.length) parts.push(`${r.skipped.length} skipped (not awaiting review)`);
  if (r.blocked.length) parts.push(`${r.blocked.length} blocked by checks`);
  if (r.conflict.length) parts.push(`${r.conflict.length} changed by someone else`);
  if (r.not_found.length) parts.push(`${r.not_found.length} not found`);
  return parts.join(', ');
}

/** Generation details worth showing a reviewer, in a fixed order, empty values left out. */
export function metaLines(meta: Record<string, string | undefined> | undefined): string[] {
  const order: [string, string][] = [['model', 'Model'], ['provider', 'Provider'], ['generated_at', 'Generated'],
    ['prompt_version', 'Prompt'], ['dataset_version', 'Dataset'], ['run_id', 'Run'], ['sub', 'Sub-type']];
  return order.filter(([k]) => meta?.[k]).map(([k, label]) => `${label}: ${meta![k]}`);
}

/** Facet chips from a {value: count} map, with display names when the server sends them. */
export function facetChips(counts: Record<string, number> | undefined, names?: Record<string, string>): { slug: string; name: string; count: number }[] {
  return Object.entries(counts ?? {}).filter(([k, n]) => k && k !== 'null' && n > 0)
    .map(([slug, count]) => ({ slug, name: names?.[slug] ?? slug.replace(/_/g, ' '), count }));
}

export type ContentV2Kind = 'listening' | 'drills' | 'words';
export type ContentV2Query = { q?: string; status?: string | null; level?: string | null; group?: string | null;
  collection?: string | null; flag?: string | null; offset?: number; limit?: number };

/** "/admin/content/drills?offset=0&limit=20&status=REVIEW&group=linking" (empty filters left out). */
export function contentV2Query(kind: ContentV2Kind, f: ContentV2Query): string {
  const sp = new URLSearchParams({ offset: String(f.offset ?? 0), limit: String(f.limit ?? 20) });
  const q = (f.q ?? '').trim().slice(0, 80);
  if (q) sp.set('q', q);
  for (const k of ['status', 'level', 'group', 'flag'] as const) if (f[k]) sp.set(k, String(f[k]));
  if (kind === 'words' && f.collection) sp.set('collection', f.collection);
  return `/admin/content/${kind}?${sp.toString()}`;
}
