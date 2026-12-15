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

/** Reviewer-facing names for the flags (generation flags, review-time checks, the same-id marker). */
export const FLAG_NAMES: Record<string, string> = {
  same_id_existing_word: 'Same id: an earlier word is stored',
  answer_length_cue: 'Answer is the longest option',
  pronunciation_detail_needs_expert_check: 'Pronunciation detail: expert check',
  ipa_needs_expert_check: 'IPA: expert check',
  informal_register: 'Informal register',
  informal_spoken_form: 'Informal spoken form',
  regional_usage_claim: 'Regional usage claim',
  answer_form_check: 'Check the answer form',
};

/**
 * The full content of a word a reviewer must check before publishing, one line per field, empty fields
 * left out: definition, example(s), IPA, part of speech and level, collection and topic, synonyms,
 * antonyms, collocations, phrasal-verb details, related words with their resolved state.
 */
export function wordReviewLines(w: Record<string, any>): string[] {
  const list = (v: unknown): string => (Array.isArray(v) ? v.filter((x) => typeof x === 'string' && x).join(', ') : '');
  const out: string[] = [];
  const add = (label: string, v: unknown) => { const t = typeof v === 'string' ? v.trim() : list(v); if (t) out.push(`${label}: ${t}`); };
  add('Headword', w.headword);
  add('Type', [w.entry_type, w.part_of_speech].filter(Boolean).join(' · '));
  add('Level', w.cefr);
  add('Collection', COLLECTION_NAMES[w.content_collection ?? ''] ?? w.content_collection);
  add('Topic', w.topic);
  add('Definition', w.simple_definition);
  add('Literal meaning', w.literal_meaning);
  add('Example', w.example);
  add('Easy example', w.easy_example);
  const ctx = Array.isArray(w.contextual_examples) ? w.contextual_examples.map((e: any) => (typeof e === 'string' ? e : e?.sentence)).filter(Boolean) : [];
  add('More examples', ctx);
  const ipa = w.pronunciation && typeof w.pronunciation === 'object'
    ? ['us', 'uk'].map((k) => (w.pronunciation[k]?.ipa ? `${k.toUpperCase()} ${w.pronunciation[k].ipa}` : '')).filter(Boolean).join(' · ')
    : [w.phonetic_us ? `US ${w.phonetic_us}` : '', w.phonetic_uk ? `UK ${w.phonetic_uk}` : ''].filter(Boolean).join(' · ');
  add('IPA', ipa);
  add('Register', w.register);
  add('Synonyms', w.synonyms);
  add('Antonyms', w.antonyms);
  add('Collocations', w.collocations);
  if (w.phrasal && typeof w.phrasal === 'object') {
    const p = w.phrasal;
    add('Phrasal verb', [p.verb, p.particle, p.separable === true ? 'separable' : p.separable === false ? 'inseparable' : '',
      p.transitive === true ? 'transitive' : p.transitive === false ? 'intransitive' : ''].filter(Boolean).join(' '));
  }
  const rel = w.relations && typeof w.relations === 'object' ? Object.entries(w.relations as Record<string, any[]>) : [];
  const relLines = rel.flatMap(([field, items]) => (Array.isArray(items) ? items : [])
    .map((e) => `${field.replace(/_/g, ' ')} ${e?.headword ?? '?'}${e?.ref ? '' : ' (not in the library)'}`));
  add('Related', relLines);
  return out;
}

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
