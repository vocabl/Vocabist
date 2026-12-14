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

/** Review flags the Phase 2 pipeline attaches to second-edition drafts: things a person should
 *  check before publishing (none of them blocks import). */
export const FLAG_LABEL: Record<string, string> = {
  regional_usage_claim: 'Check the British / American usage note',
  ipa_needs_expert_check: 'Check the pronunciation (IPA)',
  answer_form_check: 'Check the answer form',
  informal_register: 'Informal: check the usage label',
  ai_precheck_uncertain: 'AI pre-check was unsure',
  ai_precheck_unavailable: 'AI pre-check did not run',
  pronunciation_detail_needs_expert_check: 'Pronunciation detail: expert check',
  informal_spoken_form: 'Informal spoken form',
};

export function flagText(flag: string): string {
  if (FLAG_LABEL[flag]) return FLAG_LABEL[flag];
  if (flag.startsWith('sensitive_topic:')) return `Sensitive topic: ${flag.slice(16)}`;
  return flag.replace(/_/g, ' ');
}

export const BULK_MAX = 100;

/** Only records still pending review can be acted on in bulk (published ones never are). */
export function bulkSelectable(items: { id: string; status: string }[]): string[] {
  return items.filter((i) => i.status === 'REVIEW').map((i) => i.id);
}

/** The body of POST /admin/library/bulk-status, or an error a person must fix first. `confirm`
 *  repeats the count, so a stale selection cannot act on records nobody looked at. */
export function bulkBody(kind: 'scenarios' | 'comparisons', ids: string[], action: 'reject' | 'publish',
  opts: { reason?: string; reviewed?: boolean }):
  { ok: true; body: Record<string, unknown> } | { ok: false; error: string } {
  const unique = Array.from(new Set(ids));
  if (!unique.length) return { ok: false, error: 'Select at least one pending record.' };
  if (unique.length > BULK_MAX) return { ok: false, error: `Select at most ${BULK_MAX} records at a time.` };
  if (action === 'reject') {
    const reason = (opts.reason ?? '').trim();
    if (reason.length < 3) return { ok: false, error: 'Give a reason (at least 3 characters) to reject.' };
    return { ok: true, body: { kind, ids: unique, action, reason: reason.slice(0, 500), confirm: unique.length } };
  }
  if (opts.reviewed !== true) return { ok: false, error: 'Confirm you reviewed every selected record.' };
  return { ok: true, body: { kind, ids: unique, action, reviewed: true, confirm: unique.length } };
}

/** One line for a bulk result. */
export function bulkSummary(r: { action: string; changed: string[]; skipped: unknown[]; blocked: unknown[];
  conflict: string[]; not_found: string[] }): string {
  const done = r.action === 'publish' ? 'published' : 'rejected';
  const parts = [`${r.changed.length} ${done}`];
  if (r.blocked.length) parts.push(`${r.blocked.length} failed the publish checks`);
  if (r.skipped.length) parts.push(`${r.skipped.length} no longer pending`);
  if (r.conflict.length) parts.push(`${r.conflict.length} changed meanwhile`);
  if (r.not_found.length) parts.push(`${r.not_found.length} not imported`);
  return parts.join(' · ');
}
