// Tap-to-look-up in reading (app/read/[id].tsx). Pure: no React or network imports.

export type Lookup = {
  in_bank: boolean; found?: boolean; id?: string; headword: string; phonetic?: string | null;
  simple_definition: string | null; example?: string | null; cefr?: string | null; part_of_speech?: string | null;
  saved?: boolean;
  /** 'vocabist' (a published lesson), 'dictionary' (free dictionary) or 'ai' (machine-written). */
  source?: 'vocabist' | 'dictionary' | 'ai';
};

export type LookupView =
  | { kind: 'loading'; word: string }
  | { kind: 'found'; word: string; data: Lookup }
  | { kind: 'not_found'; word: string }
  | { kind: 'error'; word: string; message: string };

/** The client gives up after this long and offers Retry (the server bounds its own AI fallback). */
export const LOOKUP_TIMEOUT_MS = 20000;

/** "Habits," -> "habits"; null when there is nothing worth looking up. */
export function lookupToken(raw: string): string | null {
  const w = (raw || '').toLowerCase().replace(/[^a-z]/g, '');
  return w.length >= 3 ? w : null;
}

/** A successful response: found with a definition, otherwise not found. Never invents one. */
export function viewFromResult(word: string, r: Lookup | null | undefined): LookupView {
  if (r && r.found !== false && r.simple_definition && r.simple_definition.trim()) return { kind: 'found', word, data: r };
  return { kind: 'not_found', word };
}

/** A failed request is an error with Retry, not "no definition". */
export function lookupErrorMessage(e: { network?: boolean; status?: number; code?: string } | null | undefined): string {
  if (e?.code === 'timeout') return 'This is taking too long. Check your connection and try again.';
  if (e?.network) return "You're offline. Connect and try again.";
  if (e?.status === 401) return 'Please sign in again to look up words.';
  return "Couldn't look up this word right now. Please try again.";
}

export function sourceNote(src: Lookup['source']): string | null {
  if (src === 'ai') return 'Machine-written definition. Check a dictionary if unsure.';
  if (src === 'dictionary') return 'From a free online dictionary.';
  return null;
}
