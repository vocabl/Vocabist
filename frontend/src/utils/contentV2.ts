// Listening exercises and Listen and Repeat drills (migration 030). Pure helpers, no React
// (tests/content-v2.test.mjs); the screens in app/listening and app/drills render what these return.

import type { CategoryFacet, LibraryPage } from '@/src/utils/library';

export type AudioInfo = { available: boolean; source: 'generated_on_demand' | 'device_speech' };

export type ListeningSummary = {
  id: string; title: string; genre: string; genre_label?: string | null; topic?: string | null; level: string;
  context?: string | null; speakers: number; questions: number; estimated_duration_s?: number | null;
  word_count?: number | null; done?: boolean;
};
export type ListeningQuestion = { type: string; type_label?: string | null; prompt: string; options: string[] };
export type ListeningDetail = Omit<ListeningSummary, 'speakers' | 'questions'> & {
  speakers: { name: string; role?: string | null }[]; turns: number; variant?: string | null;
  questions: ListeningQuestion[]; audio: AudioInfo;
};
export type TranscriptTurn = { speaker: string; text: string };
export type ListeningResult = {
  results: { correct: boolean; answer: number; explanation?: string | null; evidence?: string | null }[];
  correct: number; total: number; transcript: TranscriptTurn[];
};
export type ListeningPage = LibraryPage & { items: ListeningSummary[]; genres?: CategoryFacet[]; audio_available?: boolean };

export type DrillSound = { ipa: string; verified: boolean };
export type Drill = {
  id: string; focus: string; focus_label?: string | null; level: string; text: string; tip?: string | null;
  examples: string[]; variant?: string | null; audio: AudioInfo; sound?: DrillSound; pair?: string[];
  stress?: string; pattern?: string; full_form?: string; reduced_form?: string; syllables?: string; done?: boolean;
};
export type DrillDetail = Drill & { parts: string[] };
export type DrillPage = LibraryPage & { items: Drill[]; focus?: CategoryFacet[]; audio_available?: boolean };

/** "About 1 min · 2 speakers · 4 questions" */
export function listeningMeta(x: Pick<ListeningSummary, 'estimated_duration_s'> & { speakers: number | unknown[]; questions: number | unknown[] }): string {
  const n = (v: number | unknown[]) => (Array.isArray(v) ? v.length : v);
  const parts: string[] = [];
  const s = x.estimated_duration_s ?? 0;
  if (s > 0) parts.push(s < 60 ? `About ${Math.max(10, Math.round(s / 10) * 10)} s` : `About ${Math.round(s / 60)} min`);
  const sp = n(x.speakers);
  if (sp) parts.push(sp === 1 ? '1 speaker' : `${sp} speakers`);
  const q = n(x.questions);
  if (q) parts.push(q === 1 ? '1 question' : `${q} questions`);
  return parts.join(' · ');
}

/** Every question has an answer (an option index), so Check can be sent. */
export function allAnswered(answers: (number | null)[], total: number): boolean {
  return total > 0 && answers.length === total && answers.every((a) => typeof a === 'number' && a >= 0);
}

/** "3 of 4 correct" */
export function scoreLine(r: Pick<ListeningResult, 'correct' | 'total'>): string {
  return r.correct === r.total ? `All ${r.total} correct` : `${r.correct} of ${r.total} correct`;
}

/** Playback speeds offered for a listening exercise (device speech and generated files). */
export const LISTENING_RATES = [
  { label: 'Slower', slow: true },
  { label: 'Normal', slow: false },
] as const;

/** How audio is produced, said plainly: no claim of a recording, and no accent the voice does not have. */
export function audioSourceNote(a: AudioInfo | undefined): string {
  return a?.available
    ? 'Audio is generated speech (a US English voice). If it cannot load, your phone reads the text aloud.'
    : 'Your phone reads the text aloud with its own voice.';
}

/** IPA written by the author: always shown as a guide, never as verified, unless the server says so. */
export function soundLabel(s: DrillSound | undefined): string | null {
  if (!s?.ipa) return null;
  return s.verified ? s.ipa : `${s.ipa} (guide, not checked by a phonetician)`;
}

/** Labels for each drill part, matching the server's drill_parts order: the target, pair words, examples. */
export function partLabels(d: Pick<Drill, 'text' | 'pair' | 'examples'>): string[] {
  const rows: [string, string][] = [[d.text ?? '', 'Say this'],
    ...(d.pair ?? []).map((p): [string, string] => [p, 'Compare']),
    ...(d.examples ?? []).map((e): [string, string] => [e, 'Example'])];
  return rows.filter(([t]) => String(t).trim()).map(([, label]) => label);
}

/** "Repeated 3 times" */
export function repeatLine(n: number): string {
  return n <= 0 ? 'Not repeated yet' : n === 1 ? 'Repeated once' : `Repeated ${n} times`;
}

/** Speaking screen for one drill part; the server compares the recording with its own stored text. */
export function drillSpeakHref(drillId: string, part: number, text: string): string {
  const sp = new URLSearchParams({ kind: 'drill', drill: drillId, part: String(part), text: text.slice(0, 300) });
  return `/speaking?${sp.toString()}`;
}

/** Facets from the list page in the shape LibraryFilters takes. */
export function facets(list: CategoryFacet[] | undefined): CategoryFacet[] {
  return (list ?? []).filter((f) => f && f.slug && f.name);
}
