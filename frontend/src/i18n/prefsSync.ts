/**
 * Saving preferences safely (Phase 7.2). Pure; no React or network imports.
 *
 * Every change is shown at once, sent to the server, and then:
 *   - on success, the server's copy becomes the confirmed value, except for fields the
 *     learner changed again meanwhile (a newer request is still on its way);
 *   - on failure, the fields of that request go back to the last confirmed value, unless a
 *     newer request for the same field exists.
 * So a failed save never looks saved, and an older answer never overwrites a newer choice.
 */
import type { Preferences } from './preferences';

export type FieldKey = keyof Preferences | 'daily_minutes';

/** Latest request id per field. */
export type FieldSeq = Partial<Record<FieldKey, number>>;

export function patchFields(patch: Partial<Preferences>, minutes?: number): FieldKey[] {
  const keys = Object.keys(patch) as FieldKey[];
  return minutes === undefined ? keys : [...keys, 'daily_minutes'];
}

export function markFields(seq: FieldSeq, fields: FieldKey[], id: number): FieldSeq {
  const out = { ...seq };
  for (const f of fields) out[f] = id;
  return out;
}

/** After a successful save: server values, except fields with a newer request in flight. */
export function applyConfirmed(current: Preferences, server: Preferences, seq: FieldSeq, id: number): Preferences {
  const out = { ...server } as Record<string, unknown>;
  for (const k of Object.keys(server) as (keyof Preferences)[]) {
    if ((seq[k] ?? 0) > id) out[k] = current[k];
  }
  return out as Preferences;
}

/** After a failed save: this request's fields go back to the confirmed value (newer ones stay). */
export function rollback(current: Preferences, confirmed: Preferences, fields: FieldKey[], seq: FieldSeq, id: number): Preferences {
  const out = { ...current } as Record<string, unknown>;
  for (const f of fields) {
    if (f !== 'daily_minutes' && seq[f] === id) out[f] = confirmed[f as keyof Preferences];
  }
  return out as Preferences;
}

export type SaveErrorKind = 'offline' | 'timeout' | 'outdated_server' | 'invalid' | 'signed_out' | 'server';

export class PreferenceSaveError extends Error {
  kind: SaveErrorKind;
  status: number;
  constructor(kind: SaveErrorKind, status: number, message: string) {
    super(message);
    this.name = 'PreferenceSaveError';
    this.kind = kind;
    this.status = status;
  }
}

/** Classify a failed request (fields of ApiError) so the screen can say what really happened. */
export function saveErrorKind(e: { network?: boolean; code?: string; status?: number } | null | undefined): SaveErrorKind {
  if (e?.code === 'timeout') return 'timeout';
  if (e?.network) return 'offline';
  if (e?.status === 401) return 'signed_out';
  // The API in use has no PATCH /preferences (it predates the preferences release).
  if (e?.status === 404 || e?.status === 405) return 'outdated_server';
  if (e?.status === 422 || e?.status === 400) return 'invalid';
  return 'server';
}
