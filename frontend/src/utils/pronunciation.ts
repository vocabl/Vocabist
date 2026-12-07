// Pure pronunciation helpers (no React or network imports; tested with node --test).

export type Recordings = { us_url?: string | null; uk_url?: string | null; url?: string | null };

/** Recording to play: the preferred accent, then the other labelled accent, then a recording
 *  of unknown accent (`url`). Only `us_url` / `uk_url` may ever be shown with an accent label. */
export function pickRecording(a: Recordings | null | undefined, accent: 'us' | 'uk'): string | null {
  if (!a) return null;
  const order = accent === 'uk' ? [a.uk_url, a.us_url, a.url] : [a.us_url, a.uk_url, a.url];
  return order.find((x): x is string => typeof x === 'string' && x !== '') ?? null;
}

