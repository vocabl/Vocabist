// Tap-to-look-up in reading (app/read/[id].tsx). Pure: no React or network imports.

// Same rule as src/utils/reading.ts wordKey (pure modules cannot import each other under
// node --test; tests/reading.test.mjs checks that the two agree).
const L = 'A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F';
function wordKey(raw: string): string | null {
  const m = (raw || '').replace(/[’‘ʼ`´]/g, "'").match(new RegExp(`[${L}]+(?:['\\-][${L}]+)*`));
  if (!m) return null;
  const w = m[0].toLowerCase();
  return w.replace(/[^a-z\u00C0-\u024F]/g, '').length >= 3 && w.length <= 40 ? w : null;
}

export type Lookup = {
  in_bank: boolean; found?: boolean; id?: string; headword: string; phonetic?: string | null;
  simple_definition: string | null; example?: string | null; cefr?: string | null; part_of_speech?: string | null;
  saved?: boolean;
  /** 'vocabist' (a published lesson), 'dictionary' (free dictionary) or 'ai' (machine-written). */
  source?: 'vocabist' | 'dictionary' | 'ai';
  phonetic_us?: string | null; phonetic_uk?: string | null;
  /** The form that was tapped when the entry is its base form ("studies" for "study"). */
  tapped?: string;
  /** Published words: a stored meaning that fits the sentence better than the main one. */
  context_sense?: { definition: string; example?: string | null; part_of_speech?: string | null };
  /** Dictionary or AI results: the shown meaning was chosen for the sentence. */
  in_context?: boolean;
  meaning_count?: number;
  synonyms?: string[];
  /** Distinguishes genuine missing entry from upstream dictionary/AI unavailability. */
  lookup_status?: 'not_found' | 'unavailable';
};

export type LookupView =
  | { kind: 'loading'; word: string }
  | { kind: 'found'; word: string; data: Lookup }
  | { kind: 'not_found'; word: string }
  | { kind: 'error'; word: string; message: string };

/** The client gives up after this long and offers Retry (the server bounds its own AI fallback). */
export const LOOKUP_TIMEOUT_MS = 12000;

/** "Habits," -> "habits", "Don’t" -> "don't", "Café" -> "café"; null when there is nothing worth looking up. */
export function lookupToken(raw: string): string | null {
  return wordKey(raw);
}

/** The lookup request: the word and, when known, the sentence it was read in (for the meaning). */
export function lookupPath(word: string, sentence?: string | null): string {
  const p = new URLSearchParams({ word });
  const s = (sentence || '').replace(/\s+/g, ' ').trim().slice(0, 500);
  if (s) p.set('context', s);
  return `/lookup?${p.toString()}`;
}

/** What the sheet says about how the meaning was chosen, if it was. */
export function contextNote(r: Lookup | null | undefined): string | null {
  if (!r) return null;
  if (r.context_sense) return 'In this sentence (chosen automatically from its stored meanings)';
  if (r.in_context && r.source === 'dictionary') return 'Meaning chosen to fit this sentence';
  if (r.in_context && r.source === 'ai') return 'Meaning in this sentence';
  return null;
}

/** A successful response: found with a definition, unavailable error with Retry, otherwise not found. Never invents one. */
export function viewFromResult(word: string, r: Lookup | null | undefined): LookupView {
  if (r && r.found !== false && r.simple_definition && r.simple_definition.trim()) return { kind: 'found', word, data: r };
  if (r && r.lookup_status === 'unavailable') {
    return { kind: 'error', word, message: 'Dictionary service is temporarily unavailable. Check your connection and try again.' };
  }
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
