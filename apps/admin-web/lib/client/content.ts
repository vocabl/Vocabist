// Pure helpers for the content screens (tested in tests/unit/client.test.ts).

export function countByStatus(rows: readonly { status?: string | null }[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const r of rows) {
    const k = r.status ?? 'UNKNOWN';
    out[k] = (out[k] ?? 0) + 1;
  }
  return out;
}

export type ListFilter = { q: string; status: string; level: string; category?: string };

function fold(s: string): string {
  return s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

/** Client-side search / filter for the stored situation and comparison lists (the backend returns
 *  them whole: GET /api/admin/scenarios and /comparisons, at most 2,000 rows). */
export function filterRows<T extends { status: string; level: string; title: string }>(
  rows: readonly T[], f: ListFilter, text: (r: T) => string, category?: (r: T) => string,
): T[] {
  const terms = fold(f.q).split(/\s+/).filter(Boolean);
  return rows.filter((r) => {
    if (f.status && r.status !== f.status) return false;
    if (f.level && r.level !== f.level) return false;
    if (f.category && category && category(r) !== f.category) return false;
    if (!terms.length) return true;
    const hay = fold(`${r.title} ${text(r)}`);
    return terms.every((t) => hay.includes(t));
  });
}

export function page<T>(rows: readonly T[], offset: number, limit: number): T[] {
  return rows.slice(offset, offset + limit);
}

export const LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'] as const;
export const CONTENT_STATUSES = ['REVIEW', 'PUBLISHED', 'DRAFT', 'ARCHIVED'] as const;

/** Editable fields per kind (must match backend admin_routes EDITABLE_*_FIELDS). */
export const EDITABLE = {
  scenarios: ['title', 'level', 'objective', 'context', 'dialogue', 'questions', 'vocabulary', 'key_expressions', 'regional_notes',
    'writing_task', 'response_tasks'],
  comparisons: ['title', 'level', 'summary', 'items', 'typical_errors', 'questions', 'regional_notes'],
} as const;

export type EditKind = keyof typeof EDITABLE;

export function editableJson(kind: EditKind, record: Record<string, unknown> | null | undefined): string {
  const out: Record<string, unknown> = {};
  for (const k of EDITABLE[kind]) if (record && k in record) out[k] = record[k];
  return JSON.stringify(out, null, 2);
}

/** The changed editable fields of a JSON edit, or an error to show. Unknown fields are refused. */
export function parseEdit(kind: EditKind, text: string, before: Record<string, unknown> | null | undefined):
  { ok: true; changes: Record<string, unknown> } | { ok: false; error: string } {
  let v: unknown;
  try {
    v = JSON.parse(text);
  } catch {
    return { ok: false, error: 'This is not valid JSON.' };
  }
  if (!v || typeof v !== 'object' || Array.isArray(v)) return { ok: false, error: 'Enter one JSON object.' };
  const allowed: readonly string[] = EDITABLE[kind];
  const unknown = Object.keys(v).filter((k) => !allowed.includes(k));
  if (unknown.length) return { ok: false, error: `These fields cannot be edited: ${unknown.join(', ')}.` };
  const changes: Record<string, unknown> = {};
  for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
    if (JSON.stringify(val) !== JSON.stringify(before?.[k])) changes[k] = val;
  }
  if (!Object.keys(changes).length) return { ok: false, error: 'Nothing changed.' };
  return { ok: true, changes };
}

/** Word fields editable through PATCH /api/admin/vocabulary/{id} that the form offers. */
export const WORD_FORM_FIELDS = ['simple_definition', 'easy_meaning', 'example', 'easy_example', 'phonetic_us', 'phonetic_uk',
  'part_of_speech', 'cefr', 'usage_notes', 'common_mistakes'] as const;
export type WordFormField = (typeof WORD_FORM_FIELDS)[number];

export function wordChanges(before: Record<string, unknown>, after: Record<string, string>): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  for (const k of WORD_FORM_FIELDS) {
    const now = (after[k] ?? '').trim();
    const was = typeof before[k] === 'string' ? (before[k] as string).trim() : '';
    if (now !== was) out[k] = now === '' ? null : now;
  }
  return out;
}
