/**
 * Practice sessions stored on the server (backend migration 015).
 *
 * The server keeps each session's questions in their original order and which items
 * are answered, so a session can be continued on any device, after closing the app,
 * restarting the phone or reinstalling. The server's position always wins over the
 * position remembered on this device. Pure helpers only (no network here).
 */
import type { Question, SessionResult } from '@/src/utils/practiceSession';
import type { ResumeState } from '@/src/utils/resume';

export type SessionStatus = 'active' | 'completed' | 'abandoned';

export type ServerSession = {
  session_id: string;
  status: SessionStatus;
  source: string;
  ref?: string | null;
  mode?: string | null;
  learning_day?: string | null;
  created_at?: string | null;
  last_activity_at?: string | null;
  completed_at?: string | null;
  revision: number;
  total: number;
  answered_count: number;
  correct_count: number;
  remaining: number;
  skipped: number[];
  next_position: number | null;
  answered: Record<string, { correct: boolean }>;
  completion?: { summary?: unknown; streak?: number; day_counted?: boolean } | null;
  /** Present on reads that include the items (active, get, resume). */
  questions?: Question[];
  next_question?: Question | null;
};

export type ActiveSessionResponse = { session: ServerSession | null; stored_sessions?: boolean };

/** A random id for one start request; a retry with the same id returns the same session. */
export function newRequestId(random: () => number = Math.random): string {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  let out = 'r';
  for (let i = 0; i < 23; i++) out += chars[Math.floor(random() * chars.length) % chars.length];
  return out;
}

/** Where to continue: the server's next unanswered item, or the end when all are done. */
export function resumeIndex(s: Pick<ServerSession, 'next_position' | 'total'>): number {
  return s.next_position ?? s.total;
}

/**
 * The index to show after an answer or a skip. The server decides; the local
 * `index + 1` is only used when the server did not say (an older server).
 */
export function nextIndexAfter(localIndex: number, server: Pick<ServerSession, 'next_position' | 'total'> | null | undefined): number {
  if (!server) return localIndex + 1;
  return resumeIndex(server);
}

/** The answers already recorded, in question order, for the session summary. */
export function resultsFrom(s: ServerSession): SessionResult[] {
  const qs = s.questions ?? [];
  const out: SessionResult[] = [];
  qs.forEach((q, i) => {
    const r = s.answered[String(i)];
    if (r) out.push({ word_id: q.word_id, headword: q.headword, mode: q.mode, correct: !!r.correct });
  });
  return out;
}

/** Link that continues a stored session on this device. */
export function continueHref(s: Pick<ServerSession, 'session_id' | 'source' | 'ref'>): string {
  const p = new URLSearchParams({ source: s.source, session: s.session_id });
  if (s.ref) p.set('ref', s.ref);
  return `/session?${p.toString()}`;
}

/** Only real counts: answered and remaining. */
export function continueSubtitle(s: Pick<ServerSession, 'answered_count' | 'total' | 'remaining'>): string {
  const left = s.remaining === 1 ? '1 question left' : `${s.remaining} questions left`;
  return `${s.answered_count} of ${s.total} answered · ${left}`;
}

export type ContinueChoice =
  | { kind: 'server'; session: ServerSession }
  | { kind: 'device'; resume: ResumeState }
  | null;

/**
 * Which unfinished session to offer. The server wins: when it answered, its active
 * session (or none) is the truth, and a copy on this device is not shown. The copy
 * on this device is used only when the server could not be reached, or by an older
 * server that does not store sessions.
 */
export function pickContinue(
  active: ActiveSessionResponse | undefined,
  activeFailed: boolean,
  local: ResumeState | null,
): ContinueChoice {
  if (active?.session && active.session.status === 'active') return { kind: 'server', session: active.session };
  if (active && active.stored_sessions !== false && !activeFailed) return null;
  return local ? { kind: 'device', resume: local } : null;
}

/** Whether a failed answer can be retried as is (same attempt id) or the session must be reloaded. */
export function answerFailure(status: number | undefined, message: string | undefined): 'skip' | 'closed' | 'reload' | 'retry' {
  if (status === 409 && message === 'This session is already finished.') return 'closed';
  if (status === 409 && message?.startsWith('This question is not part of this session')) return 'reload';
  if (status === 409) return 'skip';
  return 'retry';
}
