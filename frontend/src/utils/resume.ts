import { storage } from '@/src/utils/storage';

/**
 * Remembers a practice session the student left part-way, so Home can offer
 * to continue it. Answers are already saved on the server one by one; this only
 * records where the student was (source, how far) on this device.
 */
export type ResumeState = {
  userId: string;
  source: string;
  ref?: string;
  answered: number;
  total: number;
  updatedAt: number;
};

const KEY = 'vocabist.resume';
const MAX_AGE_MS = 18 * 60 * 60 * 1000;
/** Sources that can be restarted from Home with the same parameters. */
const RESUMABLE = new Set(['mission', 'topic', 'exam', 'saved', 'slipping', 'list']);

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
  return `/session?${p.toString()}`;
}
