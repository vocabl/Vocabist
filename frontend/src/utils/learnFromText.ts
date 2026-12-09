/**
 * Learn from Text (app/import.tsx): the decisions the screen makes. Pure, tested with node --test.
 *
 * The server (POST /api/extract, /api/extract-pdf) returns candidate words split by what the
 * learner already knows, each with the sentence it was found in. Nothing is saved and no
 * progress is created until the learner starts a session with the words they chose; a
 * session takes at most SESSION_MAX words (server.py, source=list).
 */

export const MAX_CHARS = 50_000;          // server.py EXTRACT_MAX_CHARS
export const MIN_CHARS = 10;
export const SESSION_MAX = 15;            // server.py: list sessions use the first 15 words

export type ExtractItem = {
  headword: string; in_bank: boolean; id: string | null; simple_definition?: string | null; cefr?: string | null;
  /** The form in the text when the entry is its base form ("borrowed" for "borrow"). */
  form?: string;
  /** The sentence the word was found in. */
  context?: string | null;
};
export type ExtractResult = {
  known: ExtractItem[]; learning: ExtractItem[]; new: ExtractItem[];
  counts: { known: number; learning: number; new: number };
  /** Words left out because they look like names (capitalised everywhere in the text). */
  skipped_names?: string[];
  /** More candidates than were returned (very long texts). */
  truncated?: boolean;
};

/** Words chosen when the result arrives: dictionary words first, at most SESSION_MAX. */
export function preselect(r: ExtractResult, max = SESSION_MAX): Set<string> {
  const ordered = [...r.new.filter((w) => w.in_bank), ...r.new.filter((w) => !w.in_bank)];
  return new Set(ordered.slice(0, max).map((w) => w.headword));
}

/** Toggle a word; adding beyond the session limit is refused (and says so). */
export function toggleWord(sel: ReadonlySet<string>, hw: string, max = SESSION_MAX): { next: Set<string>; refused: boolean } {
  const next = new Set(sel);
  if (next.has(hw)) { next.delete(hw); return { next, refused: false }; }
  if (next.size >= max) return { next: new Set(sel), refused: true };
  next.add(hw);
  return { next, refused: false };
}

/** Validation before sending; null when the text can be sent. */
export function textProblem(text: string): string | null {
  const n = text.trim().length;
  if (n < MIN_CHARS) return 'Paste a bit more text first.';
  if (text.length > MAX_CHARS) return `That text is too long. Paste up to ${MAX_CHARS.toLocaleString('en')} characters.`;
  return null;
}

/** The session for the chosen words, in the order they appear in the text. */
export function sessionHref(chosen: ReadonlySet<string>, order: readonly ExtractItem[], max = SESSION_MAX): string | null {
  // Dictionary words by id (exact); others by headword (the server looks them up and adds them).
  const list = order.filter((w) => chosen.has(w.headword)).map((w) => w.id ?? w.headword).slice(0, max);
  return list.length ? `/session?source=list&ref=${encodeURIComponent(list.join(','))}` : null;
}

/** A failed extraction, in words a learner can act on. The text they pasted is never cleared. */
export function extractErrorMessage(e: { status?: number; network?: boolean; code?: string; message?: string } | null | undefined, pdf = false): string {
  if (e?.code === 'timeout') return 'This is taking too long. Check your connection and try again.';
  if (e?.network) return "You're offline. Your text is still here; try again when you're connected.";
  if (e?.status === 413) return pdf ? 'That PDF is too large. Use a file under 8 MB.' : (e.message || 'That text is too long.');
  if (e?.status === 422 && pdf) return 'No readable text was found in that PDF. Scanned pages cannot be read; paste the text instead.';
  if (e?.status === 400 && pdf) return "That file couldn't be read as a PDF.";
  return pdf ? "Couldn't read that PDF. Please try again." : "Couldn't find words in that text. Please try again.";
}

/** "borrow (borrowed)" when the text used another form. */
export const itemLabel = (w: Pick<ExtractItem, 'headword' | 'form'>) => (w.form ? `${w.headword} (${w.form})` : w.headword);
