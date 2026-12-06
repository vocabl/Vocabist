import { storage } from '@/src/utils/storage';
import type { Question, SessionResult } from '@/src/utils/practiceSession';

/**
 * Remembers a practice session the student left part-way, on this device.
 * Answers are saved on the server one by one as they are given; this snapshot
 * only stores the question set and position so the session can continue at the
 * next unanswered question. Re-sending an already-saved answer is harmless: the
 * server recognises its attempt id and does not apply it twice.
 */
export type SessionSnapshot = {
  sessionId: string;
  questions: Question[];
  /** index of the next question to show */
  index: number;
  results: SessionResult[];
};

export type ResumeState = {
  userId: string;
  source: string;
  ref?: string;
  answered: number;
  total: number;
  updatedAt: number;
  session?: SessionSnapshot;
};

const KEY = 'vocabist.resume';
const MAX_AGE_MS = 18 * 60 * 60 * 1000;
/** Sources that can be restarted from Home with the same parameters. */
const RESUMABLE = new Set(['plan', 'mission', 'new', 'review', 'smart', 'listening', 'weak', 'topic', 'level', 'exam', 'saved', 'slipping', 'list', 'word']);

export async function saveResume(s: ResumeState): Promise<void> {
  if (!RESUMABLE.has(s.source)) return;
  if (s.answered >= s.total) return clearResume();
  await storage.setJSON(KEY, s).catch(() => {});
}

export async function clearResume(): Promise<void> {
  await storage.removeItem(KEY).catch(() => {});
}

export async function loadResume(userId: string | undefined): Promise<ResumeState | null> {
  if (!userId) return null;
  const s = await storage.getJSON<ResumeState>(KEY).catch(() => null);
  if (!s || s.userId !== userId) return null;
  if (Date.now() - s.updatedAt > MAX_AGE_MS || s.answered <= 0 || s.answered >= s.total) return null;
  return s;
}

export function resumeHref(s: ResumeState): string {
  const p = new URLSearchParams({ source: s.source });
  if (s.ref) p.set('ref', s.ref);
  if (s.session) p.set('resume', '1');
  return `/session?${p.toString()}`;
}
