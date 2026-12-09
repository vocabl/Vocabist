/**
 * Exam word lists: what a learner can open right now. No React Native imports, so
 * tests/structure.test.mjs runs it in Node.
 *
 * GET /api/exams returns every exam with its published `word_count`; Free learners cannot
 * open the exams in their plan's `locked_exams` (backend/server.py ENTITLEMENTS).
 */

export type ExamSummary = { slug: string; name: string; word_count: number; active?: boolean };

export type ExamAvailability =
  | { status: 'available'; label: string }
  | { status: 'pro'; label: string }
  | { status: 'empty'; label: string };

export function examAvailability(e: ExamSummary, lockedExams: readonly string[] | null | undefined): ExamAvailability {
  const n = Math.max(0, e.word_count || 0);
  if (n === 0) return { status: 'empty', label: 'No words published yet' };
  const words = `${n} ${n === 1 ? 'word' : 'words'}`;
  if ((lockedExams ?? []).includes(e.slug)) return { status: 'pro', label: `${words} · part of Pro` };
  return { status: 'available', label: words };
}

/** Exams that can be opened (they have words), the learner's own first, then by size. */
export function openableExams<T extends ExamSummary>(exams: readonly T[] | null | undefined): T[] {
  return (exams ?? [])
    .filter((e) => (e.word_count || 0) > 0)
    .sort((a, b) => Number(!!b.active) - Number(!!a.active) || b.word_count - a.word_count);
}

/** Every exam for the full list: openable ones first, empty ones last (shown, not tappable). */
export function sortedExams<T extends ExamSummary>(exams: readonly T[] | null | undefined): T[] {
  const all = exams ?? [];
  return [...openableExams(all), ...all.filter((e) => !((e.word_count || 0) > 0))];
}
