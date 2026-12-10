// Best-effort sign-in limiter in front of the backend's own limits (10 failures per address and
// 50 per client per 15 minutes). In-memory, so per server instance: on Vercel each instance keeps
// its own count. The backend limit per address is the authoritative one.

const WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILURES = 20;
const MAX_KEYS = 5000;

export class Limiter {
  private readonly hits = new Map<string, number[]>();
  private readonly max: number;
  private readonly windowMs: number;

  constructor(max = MAX_FAILURES, windowMs = WINDOW_MS) {
    this.max = max;
    this.windowMs = windowMs;
  }

  private recent(key: string, now: number): number[] {
    const list = (this.hits.get(key) ?? []).filter((t) => now - t < this.windowMs);
    if (list.length) this.hits.set(key, list);
    else this.hits.delete(key);
    return list;
  }

  /** Seconds to wait, or null when another attempt is allowed. */
  retryAfter(key: string, now: number): number | null {
    const list = this.recent(key, now);
    if (list.length < this.max) return null;
    const oldest = list[0] ?? now;
    return Math.max(1, Math.ceil((oldest + this.windowMs - now) / 1000));
  }

  hit(key: string, now: number): void {
    if (this.hits.size >= MAX_KEYS && !this.hits.has(key)) {
      const first = this.hits.keys().next().value;
      if (first !== undefined) this.hits.delete(first);
    }
    this.hits.set(key, [...this.recent(key, now), now]);
  }

  reset(key: string): void {
    this.hits.delete(key);
  }
}

export const loginLimiter = new Limiter();

/** The client address as the hosting platform reports it (Vercel sets x-real-ip / x-forwarded-for). */
export function clientKey(req: Request): string {
  const real = req.headers.get('x-real-ip')?.trim();
  if (real) return real.slice(0, 64);
  const fwd = req.headers.get('x-forwarded-for')?.split(',')[0]?.trim();
  return (fwd || 'unknown').slice(0, 64);
}
