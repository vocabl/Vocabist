// Pure helpers for the admin review screen. No React or network imports (tested with node --test).

export type ReviewFilters = {
  search?: string; cefr?: string; part_of_speech?: string; provenance?: string; entry_type?: string; quality?: string;
  /** Track B word collection (words.content_collection, filtered in the database). */
  collection?: string;
};

/** Track B word collections ('' = every word awaiting review). */
export const COLLECTIONS = ['', 'real_world_english', 'idioms_expressions', 'phrasal_verbs'];
export const COLLECTION_LABELS: Record<string, string> = {
  '': 'All', real_world_english: 'Real-world English', idioms_expressions: 'Idioms and expressions', phrasal_verbs: 'Phrasal verbs',
};
export const REVIEW_PAGE = 50;

/** A reject, archive or reopen needs a reason of at least 3 characters (the server refuses shorter ones). */
export function reasonReady(reason: string | undefined): boolean {
  return (reason ?? '').trim().length >= 3;
}

/**
 * Text for a failed review action. A 409 means another reviewer changed the item (or it was rejected
 * and must be reopened first): the server's sentence is kept and the reviewer is told to reload.
 */
export function reviewErrorText(status: number | undefined, message: string | undefined, fallback = 'Failed'): string {
  const text = message && message.trim() ? message.trim() : fallback;
  if (status === 409) return `${text} The list was reloaded: check the item again before acting.`;
  return text;
}

/** One line per audit row, newest first as the server sends them. */
export function auditLine(a: { created_at?: string; action: string; from_status?: string | null; to_status?: string | null;
  actor?: string; reason?: string | null }): string {
  const when = (a.created_at ?? '').replace('T', ' ').slice(0, 16);
  const move = a.from_status || a.to_status ? ` ${a.from_status ?? '–'} → ${a.to_status ?? '–'}` : '';
  return `${when} ${a.action}${move}${a.actor ? ` by ${a.actor}` : ''}${a.reason ? ` · ${a.reason}` : ''}`.trim();
}

/** Content types (words.entry_type) and the quality codes most worth filtering by. */
export const ENTRY_TYPES = ['', 'word', 'phrasal_verb', 'idiom', 'expression'];
export const PROVENANCES = ['', 'AI_GENERATED', 'CURATED', 'ADMIN'];
export const QUALITY_FILTERS = [
  '', 'AI_NOT_REVIEWED', 'MISSING_COLLOCATIONS', 'FEW_EXAMPLES', 'PRONUNCIATION_ACCENT_UNVERIFIED',
  'RELATION_UNRESOLVED', 'EXAMPLE_LACKS_WORD', 'CIRCULAR_DEFINITION',
];

export type ContentBatch = { name: string; kind: 'words' | 'articles' | 'scenarios'; count: number; by_level: Record<string, number> };

/** "p7-words-b1 · 75 (B1 75)" */
export function batchLabel(b: ContentBatch): string {
  const lv = Object.entries(b.by_level).map(([k, v]) => `${k} ${v}`).join(', ');
  return `${b.name} · ${b.count}${lv ? ` (${lv})` : ''}`;
}

/** Result line after an import. Imports never publish, so the message says where the items went. */
export function importSummary(r: { created?: string[]; exists?: string[]; rejected?: string[]; added?: string[]; skipped?: string[] }): string {
  const added = (r.created ?? r.added ?? []).length;
  const present = (r.exists ?? []).length;
  const skipped = (r.rejected ?? []).length + (r.skipped ?? []).length;
  const parts = [`${added} added for review`];
  if (present) parts.push(`${present} already present`);
  if (skipped) parts.push(`${skipped} skipped`);
  return `${parts.join(', ')}. Nothing was published.`;
}

export function reviewQuery(f: ReviewFilters, limit = REVIEW_PAGE, offset = 0): string {
  const p = [`limit=${limit}`];
  if (offset > 0) p.push(`offset=${Math.floor(offset)}`);
  for (const k of ['search', 'cefr', 'part_of_speech', 'provenance', 'entry_type', 'quality', 'collection'] as const) {
    const v = f[k]?.trim();
    if (v) p.push(`${k}=${encodeURIComponent(v)}`);
  }
  return p.join('&');
}

/** Plain-language names for quality codes (backend content_quality.py). Unknown codes are shown as-is. */
export const QUALITY_TEXT: Record<string, string> = {
  AI_NOT_REVIEWED: 'AI-written: a person must check it',
  FAMILY_INCLUDES_WORD: 'Word family contains the word itself',
  SELF_SYNONYM: 'Lists itself as a synonym',
  NON_ENGLISH_TEXT: 'Contains non-English text',
  FAMILY_INFLECTION: 'Word family lists a plural or verb form',
  CHECK_NOUN_ANTONYMS: 'Check that noun opposites are real opposites',
  RELATION_UNRESOLVED: 'A related word is not in the library',
  RELATION_CONFLICT: 'A word is listed as both similar and opposite',
  RELATION_OVERLAP: 'The same word appears in two relation lists',
  CIRCULAR_DEFINITION: 'The definition uses the word itself',
  EXAMPLE_LACKS_WORD: 'The example does not contain the word',
  MISSING_EXAMPLE: 'No example sentence',
  FEW_EXAMPLES: 'Few example sentences',
  MISSING_COLLOCATIONS: 'No word partners (collocations)',
  MALFORMED_COLLOCATIONS: 'Word partners are not short phrases with the word',
  MALFORMED_GRAMMAR_PATTERNS: 'Grammar patterns are not short phrases with the word',
  INVALID_REGISTER: 'Unknown style (register)',
  INVALID_DOMAIN: 'Unknown subject area',
  INVALID_IPA: 'Pronunciation (IPA) looks wrong',
  PRONUNCIATION_ACCENT_UNVERIFIED: 'US/UK IPA missing or identical: check both accents',
  SELF_RELATION: 'Lists itself as its own opposite or related word',
  INVALID_ENTRY_TYPE: 'Unknown entry type',
  MALFORMED_PHRASAL: 'Phrasal verb grammar is incomplete or wrong (verb, particle, object, separable)',
  MALFORMED_PRACTICE_ITEM: 'A practice question needs fixing (options, answer, explanation or blank)',
  MALFORMED_REGIONAL_NOTE: 'A regional note needs a known variety and a note',
  MALFORMED_DIALOGUE: 'A dialogue line needs a speaker and text',
  FORCED_ANTONYM: 'Idioms and expressions have no opposites',
  MALFORMED_ITEMS: 'Each compared word needs a meaning, grammar and example',
  MALFORMED_QUESTION: 'A question needs a prompt, options, answer and explanation',
  MALFORMED_ERROR: 'A typical mistake needs different wrong and right versions',
  MALFORMED_RESPONSE_TASK: 'A reply task needs a turn, prompt, target and a model answer that uses it',
  FEW_QUESTIONS: 'Too few questions',
  NO_TYPICAL_ERRORS: 'No typical mistakes listed',
};

export function qualityText(code: string): string {
  return QUALITY_TEXT[code] ?? code.replace(/_/g, ' ').toLowerCase();
}

/** The only blocking code a reviewer clears by ticking "I reviewed this". */
export function blockingAfterReview(blocking: string[] | undefined, reviewed: boolean): string[] {
  return (blocking ?? []).filter((c) => !(reviewed && c === 'AI_NOT_REVIEWED'));
}

/** One item per line (or comma), trimmed, no duplicates. */
export function parseList(text: string): string[] {
  return [...new Set(text.split(/[\n,]/).map((x) => x.trim()).filter(Boolean))];
}

export function formatList(items: string[] | null | undefined): string {
  return (items ?? []).join('\n');
}

/** Codes from a publish-gate error (detail.readiness.blocking / validation.errors). */
export function gateCodes(detail: unknown): string[] {
  if (!detail || typeof detail !== 'object') return [];
  const d = detail as { readiness?: { blocking?: { code?: string }[] }; validation?: { errors?: { code?: string }[] } };
  const codes = [...(d.readiness?.blocking ?? []), ...(d.validation?.errors ?? [])].map((x) => x?.code).filter(Boolean);
  return [...new Set(codes as string[])];
}

export type EditDraft = { simple_definition: string; example: string; collocations: string; grammar_patterns: string; register: string };

/** Only fields that actually changed are sent (the server audits field names). */
export function editChanges(
  w: { simple_definition?: string; example?: string; collocations?: string[]; grammar_patterns?: string[]; register?: string | null },
  d: EditDraft,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (d.simple_definition.trim() !== (w.simple_definition ?? '')) out.simple_definition = d.simple_definition.trim();
  if (d.example.trim() !== (w.example ?? '')) out.example = d.example.trim();
  const col = parseList(d.collocations);
  if (JSON.stringify(col) !== JSON.stringify(w.collocations ?? [])) out.collocations = col;
  const pats = parseList(d.grammar_patterns);
  if (JSON.stringify(pats) !== JSON.stringify(w.grammar_patterns ?? [])) out.grammar_patterns = pats;
  const reg = d.register || null;
  if (reg !== (w.register ?? null)) out.register = reg;
  return out;
}
