// Pure playback control shared by word and sentence audio (no expo imports, so it runs under
// plain `node --test`). audio.ts wires it to the real player and device speech.
//
// * One guard per app: every play request gets a token; a newer request, or leaving the screen
//   that started it, makes older tokens stale. A stale request never starts its next source.
// * The fallback chain tries each source in order (dictionary -> generated -> device); a source
//   that fails or throws moves on to the next; the first that really starts wins.
// * A deadline makes every request settle, so a loading indicator always ends.

export type PlaySource = 'dictionary' | 'generated' | 'device' | 'none';
export type PlayStep = { source: Exclude<PlaySource, 'none'>; run: () => Promise<boolean> };

export type PlaybackGuard = {
  /** Start a request: returns its token and stops whatever is playing. */
  begin: () => number;
  isCurrent: (token: number) => boolean;
  /** The latest token (read right after starting a request). */
  current: () => number;
  /**
   * The control that started `token` is going away: if it is still the latest request, it is
   * superseded and playback stops. A newer request from another control is left alone.
   * Returns true when something was cancelled.
   */
  cancel: (token: number | null | undefined) => boolean;
};

/** Where the request counter lives (audio.ts keeps its own `playSeq`; tests use a local one). */
export type SeqStore = { get: () => number; set: (n: number) => void };

export function createPlaybackGuard(stop: () => void, store?: SeqStore): PlaybackGuard {
  let local = 0;
  const seq = store ?? { get: () => local, set: (n: number) => { local = n; } };
  return {
    begin: () => {
      seq.set(seq.get() + 1);
      stop();
      return seq.get();
    },
    isCurrent: (token) => token === seq.get(),
    current: () => seq.get(),
    cancel: (token) => {
      if (!token || token !== seq.get()) return false;
      seq.set(seq.get() + 1);
      stop();
      return true;
    },
  };
}

/** Try each source in order while the request is current. 'none' = nothing played (or stale). */
export async function runFallback(steps: PlayStep[], stillCurrent: () => boolean): Promise<PlaySource> {
  for (const step of steps) {
    if (!stillCurrent()) return 'none';
    let ok = false;
    try {
      ok = await step.run();
    } catch {
      ok = false;                    // an unexpected player error: try the next source
    }
    if (!stillCurrent()) return 'none';
    if (ok) return step.source;
  }
  return 'none';
}

/** Resolve with `fallback` if `p` has not settled within `ms` (or rejects). Never rejects. */
export function withDeadline<T>(p: Promise<T>, ms: number, fallback: T): Promise<T> {
  return new Promise<T>((resolve) => {
    let done = false;
    const timer = setTimeout(() => { if (!done) { done = true; resolve(fallback); } }, ms);
    p.then(
      (v) => { if (!done) { done = true; clearTimeout(timer); resolve(v); } },
      () => { if (!done) { done = true; clearTimeout(timer); resolve(fallback); } },
    );
  });
}

/** Longest a Listen button may show "Loading": metadata (7 s) + sentence audio (25 s) + start (4.5 s). */
export const PLAY_DEADLINE_MS = 40_000;
