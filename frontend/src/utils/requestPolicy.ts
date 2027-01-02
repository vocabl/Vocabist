// Pure request rules (no React or native imports; tested with node --test).

type ErrorLike = { status?: unknown; network?: unknown } | null | undefined;

/**
 * React Query retries. A request that never reached the server (offline, timeout) or that
 * failed on the server (5xx) is tried once more. A 4xx answer is final: asking again gives the
 * same answer and only doubles the wait before the learner sees the message (with the 30 s
 * request limit, a hung retry used to keep a skeleton up for about a minute). 408 and 429 are
 * the exceptions that can succeed on a second try.
 */
export function shouldRetryQuery(failureCount: number, error: unknown, maxRetries = 1): boolean {
  if (failureCount >= maxRetries) return false;
  const e = error as ErrorLike;
  if (e && e.network === true) return true;
  const status = typeof e?.status === 'number' ? e.status : null;
  if (status === null) return true;                  // not an API error (e.g. a parse problem)
  if (status === 408 || status === 429) return true;
  return status === 0 || status >= 500;
}

/**
 * A 401 on an ordinary request while a token was sent means the session ended on the server
 * (expired after 7 days, signed out elsewhere, password reset). The auth layer then re-checks
 * the session once (single flight) and signs out only if /auth/me also says 401. Sign-in and
 * session endpoints themselves are excluded, so a wrong password never signs anyone out.
 */
export function isSessionExpiry(status: number, path: string, sentToken: boolean): boolean {
  if (status !== 401 || !sentToken) return false;
  const p = path.split('?')[0];
  // Admin routes answer 401 after the 12-hour admin session limit while the learner session stays valid:
  // that must never start the learner sign-out flow.
  return !p.startsWith('/auth/') && !p.startsWith('/admin/');
}
