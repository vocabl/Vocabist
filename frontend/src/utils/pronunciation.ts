// Pure pronunciation helpers (no React or network imports; tested with node --test).

export type Recordings = { us_url?: string | null; uk_url?: string | null; url?: string | null };

/** Recording to play: the preferred accent, then the other labelled accent, then a recording
 *  of unknown accent (`url`). Only `us_url` / `uk_url` may ever be shown with an accent label. */
export function pickRecording(a: Recordings | null | undefined, accent: 'us' | 'uk'): string | null {
  if (!a) return null;
  const order = accent === 'uk' ? [a.uk_url, a.us_url, a.url] : [a.us_url, a.uk_url, a.url];
  return order.find((x): x is string => typeof x === 'string' && x !== '') ?? null;
}


/** The accent label of a recording URL picked by `pickRecording`: 'us' / 'uk' only when the
 *  dictionary labelled it so, null for a recording of unknown accent. */
export function recordingAccent(a: Recordings | null | undefined, url: string | null): 'us' | 'uk' | null {
  if (!a || !url) return null;
  if (url === a.us_url) return 'us';
  if (url === a.uk_url) return 'uk';
  return null;
}

/** The line shown under the Listen button once audio really started. Generated audio is an
 *  American voice (NVIDIA Magpie en-US); the device voice is the phone's own engine. */
export function sourceLine(source: 'dictionary' | 'generated' | 'device', accent: 'us' | 'uk' | null, slow: boolean): string {
  const base = source === 'dictionary'
    ? (accent === 'us' ? 'US recording' : accent === 'uk' ? 'UK recording' : 'Recorded pronunciation (accent not stated)')
    : source === 'generated' ? 'Generated voice (American English)' : "Your device's voice";
  return slow ? `${base}, slowed down` : base;
}

/** Symbols that only one accent uses in standard dictionary IPA (same rules as the backend audit,
 *  backend/tools/content_audit.py): /ɒ/ and /əʊ/ are British; /oʊ/, /ɝ/, /ɚ/ and a rhotic /ɑːr/, /ɔːr/ are American. */
const UK_ONLY = /ɒ|əʊ|\(r\)/;
const US_ONLY = /oʊ|ɝ|ɚ|[ɑɔ]ːr|ɑr\b/;

export type IpaWord = { phonetic?: string | null; phonetic_us?: string | null; phonetic_uk?: string | null };

/**
 * The IPA line for a word. Labelled transcriptions are shown with their label. A single
 * unlabelled transcription is labelled only when its own symbols show the accent (so a British
 * /kəʊˈhɪərənt/ is never presented as the one pronunciation); otherwise it is shown as stored.
 * Nothing is invented: no transcription is created or converted.
 */
export function ipaLine(w: IpaWord | null | undefined): string | null {
  if (!w) return null;
  const us = w.phonetic_us?.trim();
  const uk = w.phonetic_uk?.trim();
  if (us && uk) return us === uk ? us : `US ${us} · UK ${uk}`;
  if (us) return `US ${us}`;
  if (uk) return `UK ${uk}`;
  const p = w.phonetic?.trim();
  if (!p) return null;
  const isUk = UK_ONLY.test(p);
  const isUs = US_ONLY.test(p);
  if (isUk && !isUs) return `UK ${p}`;
  if (isUs && !isUk) return `US ${p}`;
  return p;
}
