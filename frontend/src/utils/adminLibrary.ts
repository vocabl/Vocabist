// Admin library screen helpers (pure; tests/library.test.mjs).

export type Kind = 'scenarios' | 'comparisons';

// Must match admin_routes EDITABLE_SCENARIO_FIELDS / EDITABLE_COMPARISON_FIELDS.
export const EDITABLE: Record<Kind, readonly string[]> = {
  scenarios: ['title', 'level', 'objective', 'context', 'dialogue', 'questions', 'vocabulary', 'key_expressions',
    'regional_notes', 'writing_task', 'response_tasks'],
  comparisons: ['title', 'level', 'summary', 'items', 'typical_errors', 'questions', 'regional_notes'],
};

/** The editable part of a stored record, as pretty JSON for the edit box. */
export function editableJson(kind: Kind, record: Record<string, unknown> | null | undefined): string {
  const out: Record<string, unknown> = {};
  for (const k of EDITABLE[kind]) if (record && k in record) out[k] = record[k];
  return JSON.stringify(out, null, 2);
}

/** Changed editable fields from the edit box, or an error to show. Unknown fields are refused. */
export function parseEdit(kind: Kind, text: string, before: Record<string, unknown> | null | undefined):
  { ok: true; changes: Record<string, unknown> } | { ok: false; error: string } {
  let v: unknown;
  try { v = JSON.parse(text); } catch { return { ok: false, error: 'This is not valid JSON.' }; }
  if (!v || typeof v !== 'object' || Array.isArray(v)) return { ok: false, error: 'Enter one JSON object.' };
  const unknown = Object.keys(v as object).filter((k) => !EDITABLE[kind].includes(k));
  if (unknown.length) return { ok: false, error: `These fields cannot be edited: ${unknown.join(', ')}.` };
  const changes: Record<string, unknown> = {};
  for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
    if (JSON.stringify(val) !== JSON.stringify(before?.[k])) changes[k] = val;
  }
  if (!Object.keys(changes).length) return { ok: false, error: 'Nothing changed.' };
  return { ok: true, changes };
}

export const STATUS_LABEL: Record<string, string> = {
  NOT_IMPORTED: 'Draft (not imported)', DRAFT: 'Draft', REVIEW: 'Pending review', PUBLISHED: 'Published',
  ARCHIVED: 'Rejected / archived',
};

/** One line for an import result. */
export function importSummary(r: { added: string[]; exists: string[]; needs_migration: string[];
  not_ready: unknown[]; failed: string[] }): string {
  const parts = [`${r.added.length} added as pending review`];
  if (r.exists.length) parts.push(`${r.exists.length} already imported`);
  if (r.needs_migration.length) parts.push(`${r.needs_migration.length} need migration 026`);
  if (r.not_ready.length) parts.push(`${r.not_ready.length} failed the checks`);
  if (r.failed.length) parts.push(`${r.failed.length} could not be saved`);
  return parts.join(' · ');
}
